"""services/digitalsports.py against a real weekly page (Wood-Ridge, week of
2026-10-19, saved from call-school-ajax.php?filter=bydate)."""
import asyncio
import hashlib
import importlib.util
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

import database
from models import AppSetting, District, School, SchoolContentItem
from scheduler.cron import public_scan_cron, spread_daily_cron
from scheduler.errors import ScanError
from scheduler.jobs import athletics_calendar_scan
from services import digitalsports
from services.digitalsports import fetch_events, host_from_athletics_url, parse_week

_WEEK = (Path(__file__).parent / "fixtures" / "digitalsports_week_2026_10_19.html").read_text()


@pytest.fixture(autouse=True)
def vendor(monkeypatch):
    """A process that has never asked the vendor anything, and doesn't wait."""
    monkeypatch.setattr(digitalsports, "_vendor", digitalsports._Vendor())
    monkeypatch.setattr(digitalsports, "CRAWL_DELAY_S", 0.0)
    return digitalsports._vendor


def _today() -> date:
    return datetime.now(athletics_calendar_scan._ET).date()


def _answer(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


async def _a_day_passes():
    async with database.SessionLocal() as db:
        row = await db.get(AppSetting, digitalsports.REFUSAL_KEY)
        before = datetime.fromisoformat(row.value["refused_at"]) - timedelta(seconds=digitalsports.REFUSED_FOR_S)
        row.value = {**row.value, "refused_at": before.isoformat()}
        await db.commit()


def test_host_from_athletics_url():
    assert host_from_athletics_url("https://wood-ridgeathletics.digitalsports.com/pages/schedule/schedule.php") == "wood-ridgeathletics"
    assert host_from_athletics_url("https://wood-ridgeathletics.digitalsports.com") == "wood-ridgeathletics"
    assert host_from_athletics_url("https://www.digitalsports.com/") is None
    assert host_from_athletics_url("https://www.arbiterlive.com/m/team/4714") is None
    assert host_from_athletics_url(None) is None


def test_parse_week_reads_home_and_away_games():
    by_uid = {e["external_uid"]: e for e in parse_week(_WEEK)}
    assert len(by_uid) == 16

    away = by_uid["ds:7483894"]
    assert away["title"] == "Soccer - Boys Junior Varsity @ Hasbrouck Heights High School"
    assert away["description"] == "Hasbrouck Heights - Hitchcock Field (Soccer Field)"
    assert (away["start_date"].date(), away["start_date"].hour, away["start_date"].minute) == (date(2026, 10, 19), 16, 0)
    assert away["is_all_day"] is False

    home = by_uid["ds:7440010"]
    assert home["title"] == "Soccer - Boys Varsity vs Hasbrouck Heights High School"
    # The reschedule note is kept, the bare "Game" label is not.
    assert home["description"] == "Wood-Ridge Athletic Complex 30 Kennedy Lane- Soccer - (Rescheduled from 10-19-26)"
    assert home["kind"] == "game"


def test_parse_week_opponent_with_a_tooltip_link_and_school_events():
    by_uid = {e["external_uid"]: e for e in parse_week(_WEEK)}
    # "Leonia/Palisades" is itself a link; the venue is the details link.
    assert by_uid["ds:7499995"]["title"] == "Soccer - Girls Varsity vs Leonia/Palisades"
    assert by_uid["ds:7499995"]["description"] == "Wood-Ridge Athletic Complex 30 Kennedy Lane- Soccer"
    # A team-less school event is named from its details cell; a TBD venue is dropped.
    event = by_uid["ds:7573706"]
    assert (event["kind"], event["title"], event["description"]) == ("event", "National Junior Honor Society Induction", None)


def test_parse_week_drops_practices():
    html = _WEEK.replace("Soccer: Boys Varsity Game", "Soccer: Boys Varsity Practice")
    assert "ds:7440010" not in {e["external_uid"] for e in parse_week(html)}


def test_week_starts_tile_the_range_from_mondays():
    weeks = digitalsports._week_starts(date(2026, 10, 14), date(2026, 10, 30))
    assert weeks == [date(2026, 10, 12), date(2026, 10, 19), date(2026, 10, 26)]


@pytest.mark.anyio
async def test_fetch_events_pages_week_by_week_and_clips_to_the_window(monkeypatch):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["date"])
        return httpx.Response(200, text=_WEEK if request.url.params["date"] == "2026-10-19" else "")

    _answer(monkeypatch, handler)
    events, unread = await fetch_events("wood-ridgeathletics", date(2026, 10, 14), date(2026, 10, 21))
    assert unread == []
    assert asked == ["2026-10-12", "2026-10-19"]
    # Only events dated within [start, end] survive (Oct 19-21 of the week's 16).
    assert {e["start_date"].date() for e in events} == {date(2026, 10, 19), date(2026, 10, 20), date(2026, 10, 21)}


@pytest.mark.anyio
async def test_fetch_events_raises_when_every_week_fails(monkeypatch):
    asked = []
    _answer(monkeypatch, lambda r: asked.append(r) or httpx.Response(503))
    with pytest.raises(ScanError) as failed:
        await fetch_events("wood-ridgeathletics", date(2026, 7, 1), date(2026, 12, 31))
    assert failed.value.code == "source_unavailable"
    assert len(asked) == 3, "a site that is down isn't asked once per week of the season"


@pytest.mark.anyio
@pytest.mark.parametrize("status", [401, 403, 429])
async def test_a_refusal_stops_every_schools_scan_for_a_day(monkeypatch, status):
    asked = []
    _answer(monkeypatch, lambda r: asked.append(r.url.host) or httpx.Response(status))
    for host in ("one", "one", "two"):
        with pytest.raises(digitalsports.Refused):
            await fetch_events(host, date(2026, 7, 1), date(2026, 12, 31))
    assert asked == ["one.digitalsports.com"]

    # A deploy starts a new process, which must not ask again.
    monkeypatch.setattr(digitalsports, "_vendor", digitalsports._Vendor())
    with pytest.raises(digitalsports.Refused):
        await fetch_events("two", date(2026, 7, 1), date(2026, 12, 31))
    assert asked == ["one.digitalsports.com"]

    # A day later one request is due, and its refusal starts another day.
    await _a_day_passes()
    for host in ("two", "one"):
        with pytest.raises(digitalsports.Refused):
            await fetch_events(host, date(2026, 7, 1), date(2026, 12, 31))
    assert asked == ["one.digitalsports.com", "two.digitalsports.com"]


@pytest.mark.anyio
async def test_only_a_page_they_serve_ends_a_refusal(monkeypatch):
    status = [403]
    _answer(monkeypatch, lambda r: httpx.Response(status[0], text=""))
    week = (date(2026, 10, 19), date(2026, 10, 25))
    with pytest.raises(digitalsports.Refused):
        await fetch_events("one", *week)
    await _a_day_passes()

    status[0] = 503
    with pytest.raises(ScanError):
        await fetch_events("one", *week)
    assert await digitalsports._refused_at() is not None

    status[0] = 200
    await fetch_events("one", *week)
    assert await digitalsports._refused_at() is None


@pytest.mark.anyio
async def test_requests_say_who_we_are_and_how_to_reach_us(monkeypatch):
    sent = []
    _answer(monkeypatch, lambda r: sent.append(r.headers["user-agent"]) or httpx.Response(200, text=""))
    await fetch_events("one", date(2026, 10, 19), date(2026, 10, 25))
    assert sent == ["schoolz-athletics/1.0 (+https://schoolz.sitenaut.com/contact)"]


@pytest.mark.anyio
async def test_requests_are_one_at_a_time_and_spaced_across_schools(monkeypatch):
    clock, slept, busy = [1000.0], [], []

    async def sleep(seconds):
        slept.append(round(seconds, 3))
        clock[0] += seconds

    async def handler(request):
        assert not busy, "two requests at once"
        busy.append(1)
        await real_sleep(0)
        clock[0] += 2
        busy.pop()
        return httpx.Response(200, text="")

    real_sleep = asyncio.sleep
    monkeypatch.setattr(digitalsports, "CRAWL_DELAY_S", 10.0)
    monkeypatch.setattr(digitalsports, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(digitalsports, "asyncio", SimpleNamespace(sleep=sleep, Lock=asyncio.Lock))
    _answer(monkeypatch, handler)
    window = (date(2026, 10, 12), date(2026, 10, 25))
    await asyncio.gather(fetch_events("one", *window), fetch_events("two", *window))
    assert slept == [10.0, 10.0, 10.0]


@pytest.mark.anyio
async def test_schools_sharing_a_site_share_one_read_for_most_of_a_day(monkeypatch, vendor):
    asked = []
    _answer(monkeypatch, lambda r: asked.append(r) or httpx.Response(200, text=_WEEK if r.url.params["date"] == "2026-10-19" else ""))
    window = (date(2026, 10, 14), date(2026, 10, 21))
    first, _ = await fetch_events("shared", *window)
    first[0]["title"] = "changed by the first school's scan"
    second, _ = await fetch_events("shared", *window)
    assert len(asked) == 2 and "changed by the first school's scan" not in {e["title"] for e in second}

    vendor.weeks = {k: (at - digitalsports._WEEK_TTL_S, events) for k, (at, events) in vendor.weeks.items()}
    await fetch_events("shared", *window)
    assert len(asked) == 4


def _event(uid, day):
    at = datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=20)
    return {"external_uid": uid, "kind": "game", "team": "Soccer - Varsity", "title": f"Game {uid}", "description": None, "start_date": at, "end_date": None, "is_all_day": False}


async def _school(db, host):
    tag = uuid.uuid4().hex[:8]
    school = School(name=f"DS {tag}", slug=f"ds-{tag}", school_type="high", athletics_url=f"https://{host}.digitalsports.com/")
    db.add(school)
    await db.commit()
    return school


async def _titles(db, school):
    return set((await db.execute(select(SchoolContentItem.title).where(SchoolContentItem.school_id == school.id))).scalars())


@pytest.mark.anyio
async def test_a_week_that_could_not_be_read_keeps_its_games(monkeypatch):
    """One failed week used to delete that week's games until the next scan."""
    monday = _today() - timedelta(days=_today().weekday())
    this_week, next_week = monday + timedelta(days=6), monday + timedelta(days=9)
    answers = [([_event("a", this_week), _event("b", next_week)], [])]

    async def fake_fetch(host, start, end):
        return answers.pop(0)

    monkeypatch.setattr(athletics_calendar_scan.digitalsports, "fetch_events", fake_fetch)
    async with database.SessionLocal() as db:
        school = await _school(db, "keeps")
        await athletics_calendar_scan.run(db, {"school_id": school.id})
        await db.commit()
        assert await _titles(db, school) == {"Game a", "Game b"}

        answers.append(([_event("c", next_week)], [monday]))
        result = await athletics_calendar_scan.run(db, {"school_id": school.id})
        await db.commit()
        # The unread week's game stays; the read week's vanished one goes.
        assert await _titles(db, school) == {"Game a", "Game c"}
        assert "1 week(s) could not be read" in result


@pytest.mark.anyio
async def test_a_refused_scan_is_a_warning_and_leaves_the_games(monkeypatch):
    day = _today() + timedelta(days=2)

    async def fake_fetch(host, start, end):
        return [_event("a", day)], []

    async def refused(host, start, end):
        raise digitalsports.Refused("x.digitalsports.com answered HTTP 403")

    async with database.SessionLocal() as db:
        school = await _school(db, "refused")
        monkeypatch.setattr(athletics_calendar_scan.digitalsports, "fetch_events", fake_fetch)
        await athletics_calendar_scan.run(db, {"school_id": school.id})
        await db.commit()
        monkeypatch.setattr(athletics_calendar_scan.digitalsports, "fetch_events", refused)
        result = await athletics_calendar_scan.run(db, {"school_id": school.id})
        assert result.startswith("WARNING[source_blocked]: x.digitalsports.com answered HTTP 403")
        assert await _titles(db, school) == {"Game a"}


@pytest.mark.anyio
async def test_the_season_is_read_first_and_weekly_and_the_next_weeks_otherwise(monkeypatch):
    asked = []

    async def fake_fetch(host, start, end):
        asked.append((end - start).days)
        return ([_event("a", _today() + timedelta(days=2))] if len(asked) == 1 else []), []

    monkeypatch.setattr(athletics_calendar_scan.digitalsports, "fetch_events", fake_fetch)
    today = _today().weekday()
    host = next(h for h in (f"h{i}" for i in range(100)) if int(hashlib.sha256(h.encode()).hexdigest(), 16) % 7 != today)
    weekly = next(h for h in (f"h{i}" for i in range(100)) if int(hashlib.sha256(h.encode()).hexdigest(), 16) % 7 == today)
    async with database.SessionLocal() as db:
        school = await _school(db, host)
        await athletics_calendar_scan.run(db, {"school_id": school.id})
        await db.commit()
        result = await athletics_calendar_scan.run(db, {"school_id": school.id})
        # Nothing on in the next weeks (a school break) isn't a warning, and removes nothing.
        assert "no games listed" in result and not result.startswith("WARNING")
        assert await _titles(db, school) == {"Game a"}
        school.athletics_url = f"https://{weekly}.digitalsports.com/"
        await db.commit()
        result = await athletics_calendar_scan.run(db, {"school_id": school.id})
        assert result.startswith("WARNING[no_digitalsports_events]")
    assert asked == [210, 24, 210]


def test_daily_scans_are_spread_over_the_day_but_never_1_or_2_am():
    crons = [spread_daily_cron("athletics_calendar.scan", str(i)).split() for i in range(2000)]
    assert {int(hour) for _, hour, *_ in crons} == {0, *range(3, 24)}
    assert all(rest == ["*", "*", "*"] and 0 <= int(minute) < 60 for minute, _, *rest in crons)


def test_the_migration_and_the_app_agree_on_both_crons():
    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0162_daily_digitalsports_scans.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    for target in (str(uuid.uuid4()) for _ in range(50)):
        assert migration._old_cron(target) == public_scan_cron("athletics_calendar.scan", target)
        assert migration._new_cron(target) == spread_daily_cron("athletics_calendar.scan", target)


@pytest.mark.anyio
async def test_a_site_shared_by_a_high_school_and_middle_school_is_split_by_team(monkeypatch):
    """Robbinsville's one site lists both schools, middle-school teams by name.
    A site with no sibling on it keeps every team, whatever they are called."""
    start = datetime(2026, 10, 14, 20, 0, tzinfo=UTC)

    def game(uid, team):
        return {"external_uid": uid, "kind": "game", "team": team, "title": f"{team} vs X", "description": None, "start_date": start, "end_date": None, "is_all_day": False}

    async def fake_fetch(host, window_start, window_end):
        return [game("1", "Soccer - Boys Varsity"), game("2", "Soccer - Boys Middle School")], []

    monkeypatch.setattr(athletics_calendar_scan.digitalsports, "fetch_events", fake_fetch)
    tag = uuid.uuid4().hex[:8]
    url = f"https://shared{tag}.digitalsports.com/pages/schedule/schedule.php"

    async with database.SessionLocal() as db:
        district = District(name=f"DS District {tag}")
        db.add(district)
        await db.flush()
        high = School(name=f"DS High {tag}", slug=f"ds-high-{tag}", school_type="high", district_id=district.id, athletics_url=url)
        middle = School(name=f"DS Middle {tag}", slug=f"ds-middle-{tag}", school_type="middle", district_id=district.id, athletics_url=url)
        alone = School(name=f"DS Alone {tag}", slug=f"ds-alone-{tag}", school_type="high", athletics_url=f"https://alone{tag}.digitalsports.com/")
        db.add_all([high, middle, alone])
        await db.commit()

        async def teams(school):
            await athletics_calendar_scan.run(db, {"school_id": school.id})
            await db.flush()
            rows = (await db.execute(select(SchoolContentItem).where(SchoolContentItem.school_id == school.id))).scalars().all()
            return {r.title for r in rows}

        assert await teams(high) == {"Soccer - Boys Varsity vs X"}
        assert await teams(middle) == {"Soccer - Boys Middle School vs X"}
        assert await teams(alone) == {"Soccer - Boys Varsity vs X", "Soccer - Boys Middle School vs X"}
