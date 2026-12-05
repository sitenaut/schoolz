import os
import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

import pytest

import database
from models import District, School
from scheduler.jobs import lunch_menu_scan

_TZ = ZoneInfo("America/New_York")


async def _district() -> District:
    tag = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        d = District(name=f"District {tag}", food_services_menu_url="https://x.test/menus")
        db.add(d)
        await db.flush()
        db.add(School(name=f"High {tag}", slug=f"high-{tag}", district_id=d.id, school_type="high"))
        await db.commit()
        await db.refresh(d)
    return d


def _fake(monkeypatch, month: int, today: date):
    label = f"{lunch_menu_scan._MONTHS[month - 1]} 2026"
    url = f"https://x.test/{label.replace(' ', '')}.pdf"

    async def discover(page_url, school_types=None, schools=None):
        return [{"school_type": "high", "meal_type": "lunch", "period_label": label, "pdf_url": url}]

    async def parse(pdf_url, period_label, meal_type=None):
        return [{"date": datetime(2026, month, 15, tzinfo=_TZ), "description": "Pizza", "notes": None}]

    monkeypatch.setattr(lunch_menu_scan, "discover_current_menus", discover)
    monkeypatch.setattr(lunch_menu_scan, "parse_menu_pdf", parse)
    monkeypatch.setattr(lunch_menu_scan, "_today", lambda: today)


@pytest.mark.anyio
async def test_last_months_menu_still_posted_is_a_warning(monkeypatch):
    d = await _district()
    _fake(monkeypatch, 9, date(2026, 10, 4))
    async with database.SessionLocal() as db:
        first = await lunch_menu_scan.run(db, {"district_id": d.id})
        assert first.startswith("WARNING[menu_out_of_date]:") and "isn't October's" in first
        # ...and it stays a warning on every later run, not just the first.
        again = await lunch_menu_scan.run(db, {"district_id": d.id})
        assert again.startswith("WARNING[menu_out_of_date]:") and "0 newly parsed" in again


@pytest.mark.anyio
async def test_current_month_menu_is_success(monkeypatch):
    d = await _district()
    _fake(monkeypatch, 10, date(2026, 10, 4))
    async with database.SessionLocal() as db:
        result = await lunch_menu_scan.run(db, {"district_id": d.id})
        assert result == "found 1 menu(s), 1 newly parsed"


@pytest.mark.anyio
async def test_no_warning_over_the_summer(monkeypatch):
    d = await _district()
    _fake(monkeypatch, 6, date(2026, 7, 20))
    async with database.SessionLocal() as db:
        result = await lunch_menu_scan.run(db, {"district_id": d.id})
        assert not result.startswith("WARNING")


@pytest.mark.anyio
async def test_a_dead_menu_link_skips_that_file_not_the_scan(monkeypatch):
    # Willingboro, 2026-12-02: the page linked an "Elementary Breakfast" PDF
    # that 404s, and the whole scan failed with it.
    import httpx
    from sqlalchemy import select

    from models import LunchMenu, LunchMenuItem

    d = await _district()
    gone = "https://x.test/Breakfast.pdf"
    good = "https://x.test/Lunch.pdf"

    async def discover(page_url, school_types=None, schools=None):
        return [
            {"school_type": "high", "meal_type": "breakfast", "period_label": "October 2026", "pdf_url": gone},
            {"school_type": "high", "meal_type": "lunch", "period_label": "October 2026", "pdf_url": good},
        ]

    async def parse(pdf_url, period_label, meal_type=None):
        if pdf_url == gone:
            req = httpx.Request("GET", pdf_url)
            raise httpx.HTTPStatusError("not found", request=req, response=httpx.Response(404, request=req))
        # A day longer than the column (Springfield's newsletter menu, 2026-11-30) is cut, not fatal.
        return [{"date": datetime(2026, 10, 15, tzinfo=_TZ), "description": "Pizza " * 120, "notes": None}]

    monkeypatch.setattr(lunch_menu_scan, "discover_current_menus", discover)
    monkeypatch.setattr(lunch_menu_scan, "parse_menu_pdf", parse)
    monkeypatch.setattr(lunch_menu_scan, "_today", lambda: date(2026, 10, 4))
    async with database.SessionLocal() as db:
        result = await lunch_menu_scan.run(db, {"district_id": d.id})
        assert result.startswith("WARNING[menu_link_dead]:") and "1 newly parsed" in result
        assert "high breakfast October 2026" in result
        await db.flush()
        stored = (
            await db.execute(select(LunchMenuItem.description).join(LunchMenu).where(LunchMenu.district_id == d.id))
        ).scalars().all()
        assert [len(s) for s in stored] == [500] and stored[0].endswith("…")


@pytest.mark.anyio
async def test_a_menu_file_that_fails_otherwise_still_fails_the_scan(monkeypatch):
    import httpx

    d = await _district()
    _fake(monkeypatch, 10, date(2026, 10, 4))

    async def parse(pdf_url, period_label, meal_type=None):
        req = httpx.Request("GET", pdf_url)
        raise httpx.HTTPStatusError("server error", request=req, response=httpx.Response(500, request=req))

    monkeypatch.setattr(lunch_menu_scan, "parse_menu_pdf", parse)
    async with database.SessionLocal() as db:
        with pytest.raises(httpx.HTTPStatusError):
            await lunch_menu_scan.run(db, {"district_id": d.id})


@pytest.mark.anyio
async def test_a_dead_link_found_while_discovering_is_reported_not_fatal(monkeypatch):
    # Willingboro's MySchoolPlate page: discovery opens each PDF to read its
    # month, so the dead "Elementary Breakfast" link failed there, before
    # any menu was parsed (2026-12-03).
    import httpx

    from services import lunch_menu, myschoolplate

    gone = "https://images.example/Elementary-Breakfast.pdf"
    good = "https://images.example/Elementary-Lunch.pdf"

    async def config(client, tenant):
        return object()

    async def locations(client, cfg):
        return [{"key": "elementary-school"}]

    async def page(url, **kw):
        return {"html": f'<a href="{gone}">Elementary Breakfast</a><a href="{good}">Elementary Lunch</a>'}

    async def period(pdf_url):
        if pdf_url == gone:
            req = httpx.Request("GET", pdf_url)
            raise httpx.HTTPStatusError("not found", request=req, response=httpx.Response(404, request=req))
        return "December 2026"

    monkeypatch.setattr(myschoolplate, "fetch_config", config)
    monkeypatch.setattr(myschoolplate, "fetch_locations", locations)
    monkeypatch.setattr(lunch_menu.scraper_client, "fetch_html", page)
    monkeypatch.setattr(lunch_menu, "_myschoolplate_pdf_period", period)
    entries = await lunch_menu.discover_current_menus("https://willingboro.myschoolplate.com/en/locations")
    assert entries == [
        {"school_type": "elementary", "meal_type": "breakfast", "period_label": None, "pdf_url": gone, "dead": True},
        {"school_type": "elementary", "meal_type": "lunch", "period_label": "December 2026", "pdf_url": f"{good}#December-2026"},
    ]

    d = await _district()

    async def discover(page_url, school_types=None, schools=None):
        return [{**e, "school_type": "high"} for e in entries]

    async def parse(pdf_url, period_label, meal_type=None):
        return [{"date": datetime(2026, 12, 15, tzinfo=_TZ), "description": "Pizza", "notes": None}]

    monkeypatch.setattr(lunch_menu_scan, "discover_current_menus", discover)
    monkeypatch.setattr(lunch_menu_scan, "parse_menu_pdf", parse)
    monkeypatch.setattr(lunch_menu_scan, "_today", lambda: date(2026, 12, 3))
    async with database.SessionLocal() as db:
        result = await lunch_menu_scan.run(db, {"district_id": d.id})
    assert result == "WARNING[menu_link_dead]: found 2 menu(s), 1 newly parsed; the page links files that aren't there: high breakfast"
