"""Summer camps on Localz: the camp list import (resources/camps.py), the
camps page API (routers/camps.py), the `camp` block on a listing, and
reminders with their email job (scheduler/jobs/resources_camps.py)."""
import os

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

import database
from main import app
from models import CampDetails, CampReminder, OutboundEmail, ResourceService, User
from resources import camps
from scheduler.jobs import resources_camps
from tests.test_account import _register

pytestmark = pytest.mark.anyio

# Cherry Hill 08002's ZIP center sits in this half-degree box.
BOX = {"south": 39.5, "west": -75.5, "north": 40.0, "east": -74.5}


def _record(**overrides) -> dict:
    tag = uuid.uuid4().hex[:8]
    record = {
        "key": f"test-camp-{tag}",
        "organization": f"0000 Test Arts Center {tag}",
        "program_name": f"0000 Test Theatre Camp {tag}",
        "county": "Camden",
        "town": "Cherry Hill",
        "zip": "08002",
        "address": "1 Test Way, Cherry Hill, NJ 08002",
        "phone": "856-555-0101",
        "email": "camp@example.org",
        "website": "https://example.org/camp",
        "registration_url": "https://example.org/register",
        "subjects": ["theatre", "dance", "not-a-subject"],
        "age_min": 6,
        "age_max": 12,
        "summary": "Week-long musical theatre camps ending in a show.",
        "ages_text": "Ages 6-12",
        "dates_text": "June 29 - August 7, weekly",
        "hours_text": "9am-3pm",
        "price_text": "$325 a week",
        "free": False,
        "financial_aid": True,
        "season_year": 2026,
        "registration_opens": "Registration opens February 2",
        "registration_opens_on": "2027-02-02",
        "confirmed": True,
        "source_urls": ["https://example.org/camp", "javascript:alert(1)"],
        "checked_on": "2026-12-18",
    }
    record.update(overrides)
    return record


async def _load(records: list[dict]) -> dict:
    async with database.SessionLocal() as db:
        return await camps.load(db, records)


async def _details(key: str) -> CampDetails | None:
    async with database.SessionLocal() as db:
        return (await db.execute(select(CampDetails).where(CampDetails.source_key == key))).scalar_one_or_none()


async def _listing(listing_id: str) -> ResourceService:
    async with database.SessionLocal() as db:
        row = await db.get(ResourceService, listing_id)
        assert row is not None
        return row


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


# ---- the bundled list ----------------------------------------------------------------


def test_the_bundled_camp_list_is_clean():
    records = camps.camp_list()
    assert len(records) > 300
    keys = [r["key"] for r in records]
    assert len(keys) == len(set(keys))
    for r in records:
        assert r.get("organization") or r.get("program_name")
        d = camps.details(r)
        assert set(d["subjects"]) <= set(camps.SUBJECTS)
        for url in d["source_urls"] + [d["registration_url"]]:
            assert url is None or url.startswith(("http://", "https://"))
        email = camps.listing_fields(r, d)["email"]
        assert email is None or not camps._FREE_MAIL.search(email)


# ---- import -----------------------------------------------------------------------------


async def test_a_new_program_becomes_our_own_camp_listing_with_details():
    record = _record()
    summary = await _load([record])
    assert summary["new"] == 1
    d = await _details(record["key"])
    assert d is not None
    row = await _listing(d.resource_service_id)
    assert row.source == camps.SOURCE and row.status == "active"
    assert row.taxonomy_codes == [camps.CAMP_CODE] and "kids-family" in row.categories
    assert (row.city, row.postal_code) == ("Cherry Hill", "08002") and row.latitude is not None
    assert row.last_assured_on == date(2026, 12, 18)
    assert d.subjects == ["theatre", "dance"]
    assert (d.age_min, d.age_max, d.season_year) == (6, 12, 2026)
    assert d.registration_opens_on == date(2027, 2, 2)
    assert d.source_urls == ["https://example.org/camp"]


async def test_an_unconfirmed_program_claims_no_confirmation_date_and_no_personal_email():
    record = _record(confirmed=False, email="someone@gmail.com")
    await _load([record])
    d = await _details(record["key"])
    row = await _listing(d.resource_service_id)
    assert d.confirmed is False and row.last_assured_on is None
    assert row.email is None


async def test_a_camp_another_source_lists_gets_the_details_and_keeps_its_own_fields():
    tag = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        theirs = ResourceService(
            source="childcarenj", source_record_id=f"t-{tag}", name=f"0000 Sunny Camp {tag}",
            organization_name=f"0000 Sunny Camp {tag}", city="Cherry Hill", postal_code="08002",
            phone="856-555-0199", taxonomy_codes=[camps.CAMP_CODE], taxonomy_names=["Summer Camps"],
            categories=["kids-family"], missing_core=[], required_documents=[], languages=[],
        )
        db.add(theirs)
        await db.commit()
        theirs_id = theirs.id
    record = _record(organization=f"0000 Sunny Camp {tag}", program_name=None, phone="609-555-0000")
    summary = await _load([record])
    assert summary["matched"] == 1
    d = await _details(record["key"])
    assert d.resource_service_id == theirs_id
    row = await _listing(theirs_id)
    assert row.source == "childcarenj" and row.phone == "856-555-0199"


def test_names_match_without_asides_or_on_their_first_words():
    ours = camps._keys("Camp Creek Run (Project HEAL @ Camp Creek Run)", None)
    assert camps._same_name(ours, camps._keys("Camp Creek Run"))
    assert camps._same_name(camps._keys("Deptford Eventure Center"), camps._keys("Deptford Eventure Center-Camp Eventure"))
    assert not camps._same_name(camps._keys("YMCA"), camps._keys("YMCA Camp Ockanickon"))
    assert not camps._same_name(camps._keys("Life Time Mount Laurel"), camps._keys("Life Time Fitness Camp"))


async def test_a_same_name_camp_in_another_town_is_not_matched():
    tag = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        db.add(ResourceService(
            source="childcarenj", source_record_id=f"t-{tag}", name=f"0000 Twin Camp {tag}", city="Vineland",
            postal_code="08360", taxonomy_codes=[camps.CAMP_CODE], categories=["kids-family"], missing_core=[],
            required_documents=[], languages=[],
        ))
        await db.commit()
    record = _record(organization=f"0000 Twin Camp {tag}", program_name=None)
    summary = await _load([record])
    assert summary["matched"] == 0 and summary["new"] == 1
    assert (await _listing((await _details(record["key"])).resource_service_id)).source == camps.SOURCE


async def test_loading_again_skips_unchanged_and_updates_changed():
    record = _record()
    await _load([record])
    assert (await _load([record]))["unchanged"] == 1
    changed = {**record, "price_text": "$350 a week"}
    assert (await _load([changed]))["changed"] == 1
    d = await _details(record["key"])
    assert d.price_text == "$350 a week"
    assert (await _listing(d.resource_service_id)).fees == "$350 a week"


async def test_a_provider_owned_field_and_a_hidden_listing_survive_a_load():
    record = _record()
    await _load([record])
    d = await _details(record["key"])
    async with database.SessionLocal() as db:
        await db.execute(
            update(ResourceService).where(ResourceService.id == d.resource_service_id)
            .values(phone="856-555-0777", provider_owned_fields=["phone"], status="hidden")
        )
        await db.commit()
    await _load([{**record, "phone": "856-555-0102", "price_text": "$1"}])
    row = await _listing(d.resource_service_id)
    assert row.phone == "856-555-0777" and row.status == "hidden"


async def test_a_program_that_left_the_list_is_retired():
    kept, dropped = _record(), _record()
    await _load([kept, dropped])
    gone = await _details(dropped["key"])
    summary = await _load([kept])
    assert summary["retired"] == 1
    assert await _details(dropped["key"]) is None
    assert (await _listing(gone.resource_service_id)).status == "inactive"
    # It comes back if the list has it again.
    await _load([kept, dropped])
    back = await _details(dropped["key"])
    assert (await _listing(back.resource_service_id)).status == "active"


# ---- public API -----------------------------------------------------------------------


async def test_camp_search_returns_camps_in_the_box_with_details():
    record = _record()
    await _load([record])
    listing_id = (await _details(record["key"])).resource_service_id
    async with _client() as client:
        res = await client.post("/camps/search", json={"county": "Camden", "box": BOX})
        assert res.status_code == 200, res.text
        item = next(i for i in res.json()["items"] if i["id"] == listing_id)
        assert item["has_details"] and item["subjects"] == ["theatre", "dance"]
        assert item["price_text"] == "$325 a week" and item["confirmed"] is True
        assert round(item["latitude"], 3) == item["latitude"]
        # No place picked yet: the counties the list covers.
        assert listing_id in {i["id"] for i in (await client.post("/camps/search", json={})).json()["items"]}


async def test_an_unplaced_camp_is_found_by_its_county():
    record = _record(zip=None, address=None)
    await _load([record])
    listing_id = (await _details(record["key"])).resource_service_id
    async with _client() as client:
        items = (await client.post("/camps/search", json={"county": "Camden"})).json()["items"]
        assert listing_id in {i["id"] for i in items}
        other = (await client.post("/camps/search", json={"county": "Sussex"})).json()["items"]
        assert listing_id not in {i["id"] for i in other}


async def test_a_listing_page_carries_its_camp_details():
    record = _record()
    await _load([record])
    listing_id = (await _details(record["key"])).resource_service_id
    async with _client() as client:
        ours = (await client.get(f"/resources/{listing_id}")).json()
        camp = ours["camp"]
        assert camp["subjects"] == ["theatre", "dance"] and camp["checked_on"] == "2026-12-18"
        assert ours["is_camp"] is True
        plain = (await client.get(f"/resources/{await _seed_plain()}")).json()
        assert plain["camp"] is None and plain["is_camp"] is False


async def test_another_sources_camp_is_a_camp_without_details():
    """A listing NJ 211 typed as a camp that the camp list doesn't cover: on
    the camps page, so its page says it's a camp too, with no details."""
    theirs = await _seed_plain(taxonomy_codes=[camps.CAMP_CODE], name="0000 Test Day Camp")
    async with _client() as client:
        listing = (await client.get(f"/resources/{theirs}")).json()
    assert listing["is_camp"] is True and listing["camp"] is None


async def _seed_plain(**overrides) -> str:
    async with database.SessionLocal() as db:
        fields = {
            "source": "test", "source_record_id": f"t-{uuid.uuid4()}", "name": "Test Pantry",
            "taxonomy_codes": ["BD-1800.2000"], "categories": ["food"], "missing_core": [],
            "required_documents": [], "languages": [],
        }
        row = ResourceService(**{**fields, **overrides})
        db.add(row)
        await db.commit()
        return row.id


# ---- reminders ---------------------------------------------------------------------------


async def test_reminders_need_an_account_and_belong_to_it():
    record = _record()
    await _load([record])
    listing_id = (await _details(record["key"])).resource_service_id
    async with _client() as client:
        assert (await client.put(f"/camps/reminders/{listing_id}")).status_code == 401
        _, _, mine = await _register(client)
        _, _, theirs = await _register(client)
        assert (await client.put(f"/camps/reminders/{listing_id}", headers=mine)).status_code == 204
        assert (await client.put(f"/camps/reminders/{listing_id}", headers=mine)).status_code == 204  # idempotent
        listed = (await client.get("/camps/reminders", headers=mine)).json()
        assert [r["resource_service_id"] for r in listed] == [listing_id] and listed[0]["season_year"] == 2026
        assert (await client.get("/camps/reminders", headers=theirs)).json() == []
        assert (await client.put(f"/camps/reminders/{await _seed_plain()}", headers=mine)).status_code == 404
        assert (await client.delete(f"/camps/reminders/{listing_id}", headers=mine)).status_code == 204
        assert (await client.get("/camps/reminders", headers=mine)).json() == []


async def test_an_admin_sees_how_many_reminders_each_camp_has_and_never_whose():
    busy, quiet = _record(), _record()
    await _load([busy, quiet])
    busy_id = (await _details(busy["key"])).resource_service_id
    quiet_id = (await _details(quiet["key"])).resource_service_id
    async with _client() as client:
        _, _, first = await _register(client)
        _, _, second = await _register(client)
        assert (await client.get("/camps/reminder-counts")).status_code == 401
        assert (await client.get("/camps/reminder-counts", headers=first)).status_code == 403
        me = (await client.get("/auth/me", headers=first)).json()
        async with database.SessionLocal() as db:
            await db.execute(update(User).where(User.id == me["id"]).values(is_admin=True))
            await db.commit()
        before = (await client.get("/camps/reminder-counts", headers=first)).json()
        for headers, listing_id in ((first, busy_id), (second, busy_id), (second, quiet_id)):
            assert (await client.put(f"/camps/reminders/{listing_id}", headers=headers)).status_code == 204
        res = await client.get("/camps/reminder-counts", headers=first)
        assert res.status_code == 200, res.text
        counts = res.json()

    by_camp = {c["resource_service_id"]: c for c in counts["camps"]}
    assert by_camp[busy_id]["reminders"] == 2 and by_camp[quiet_id]["reminders"] == 1
    assert by_camp[busy_id]["name"] == busy["program_name"]
    order = [c["resource_service_id"] for c in counts["camps"]]
    assert order.index(busy_id) < order.index(quiet_id)  # most asked-for first
    # Three reminders from two accounts: people are counted once each.
    assert counts["reminders"] - before["reminders"] == 3 and counts["people"] - before["people"] == 2
    assert len(counts["camps"]) - len(before["camps"]) == 2
    # Counts and the camp, nothing of the people behind them.
    assert set(counts) == {"reminders", "people", "camps"}
    assert all(set(c) == {"resource_service_id", "name", "reminders"} for c in counts["camps"])
    assert me["email"] not in res.text


async def test_deleting_the_account_deletes_its_camp_reminders():
    record = _record()
    await _load([record])
    listing_id = (await _details(record["key"])).resource_service_id
    async with _client() as client:
        _, _, headers = await _register(client)
        await client.put(f"/camps/reminders/{listing_id}", headers=headers)
        me = (await client.get("/auth/me", headers=headers)).json()
        gone = await client.request("DELETE", "/auth/me", json={"confirm": "DELETE", "password": "password123"}, headers=headers)
        assert gone.status_code == 204, gone.text
    async with database.SessionLocal() as db:
        assert (await db.execute(select(CampReminder).where(CampReminder.user_id == me["id"]))).first() is None


async def _reminder_for(record: dict) -> tuple[str, str]:
    await _load([record])
    listing_id = (await _details(record["key"])).resource_service_id
    async with _client() as client:
        email, _, headers = await _register(client)
        assert (await client.put(f"/camps/reminders/{listing_id}", headers=headers)).status_code == 204
    async with database.SessionLocal() as db:
        await db.execute(
            update(CampReminder).where(CampReminder.resource_service_id == listing_id)
            .values(created_at=datetime(2026, 12, 18, tzinfo=UTC))
        )
        await db.commit()
    return listing_id, email


async def _queued(listing_id: str) -> list[OutboundEmail]:
    async with database.SessionLocal() as db:
        rows = (await db.execute(select(OutboundEmail).where(OutboundEmail.kind == "camp_reminder"))).scalars().all()
        return [r for r in rows if listing_id in (r.body or "")]


async def test_a_reminder_emails_the_day_before_registration_opens_and_only_once():
    listing_id, email = await _reminder_for(_record())
    async with database.SessionLocal() as db:
        await resources_camps.queue_reminders(db, date(2027, 1, 30))
    assert await _queued(listing_id) == []
    async with database.SessionLocal() as db:
        await resources_camps.queue_reminders(db, date(2027, 2, 1))
    sent = await _queued(listing_id)
    assert len(sent) == 1 and sent[0].to_address == email
    assert "registration opens Tuesday, February 2" in sent[0].body
    assert f"/localz/r/{listing_id}" in sent[0].body
    async with database.SessionLocal() as db:
        await resources_camps.queue_reminders(db, date(2027, 2, 2))
    assert len(await _queued(listing_id)) == 1


async def test_a_reminder_emails_when_next_summer_is_posted():
    record = _record(registration_opens_on=None)
    listing_id, _ = await _reminder_for(record)
    async with database.SessionLocal() as db:
        await resources_camps.queue_reminders(db, date(2027, 1, 10))
    assert await _queued(listing_id) == []
    await _load([{**record, "season_year": 2027, "dates_text": "June 28 - August 6"}])
    async with database.SessionLocal() as db:
        await resources_camps.queue_reminders(db, date(2027, 1, 11))
        await resources_camps.queue_reminders(db, date(2027, 1, 12))
    sent = await _queued(listing_id)
    assert len(sent) == 1 and "summer 2027 details are posted" in sent[0].body


def test_the_season_ahead_turns_over_in_september():
    assert resources_camps.current_season(date(2026, 12, 18)) == 2027
    assert resources_camps.current_season(date(2027, 6, 1)) == 2027
    assert resources_camps.current_season(date(2027, 9, 1)) == 2028


def test_an_opening_long_past_is_not_announced():
    reminder = CampReminder(created_at=datetime(2026, 12, 18, tzinfo=UTC), season_year=2026)
    details = CampDetails(registration_opens_on=date(2027, 2, 2), season_year=2026)
    assert not resources_camps._opens_due(reminder, details, date(2027, 2, 20))
    assert resources_camps._opens_due(reminder, details, date(2027, 2, 5))
    late = CampReminder(created_at=datetime(2027, 2, 10, tzinfo=UTC), season_year=2026)
    assert not resources_camps._opens_due(late, details, date(2027, 2, 5))
    assert timedelta(days=resources_camps.OPENS_LATE_DAYS) == timedelta(days=7)
