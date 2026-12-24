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
    named = [ref for r in records for ref in r.get("merges") or []]
    assert len(named) == len(set(named)), "a listing can be merged into one camp only"
    for ref in named:
        source, _, record_id = ref.partition(":")
        assert source in ("camps", "childcarenj", "nj211") and record_id
        assert not (source == "camps" and record_id in keys), f"{record_id} is still on the list"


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


async def _other_listing(**overrides) -> str:
    tag = uuid.uuid4().hex[:8]
    fields = {
        "source": "childcarenj", "source_record_id": f"t-{tag}", "name": f"0000 State Camp {tag}",
        "organization_name": f"0000 State Camp {tag}", "city": "Cherry Hill", "postal_code": "08002",
        "description": "Licensed youth camp. Ages: preschoolers. Accepts state child care assistance (CCAP).",
        "taxonomy_codes": [camps.CAMP_CODE], "taxonomy_names": ["Summer Camps"], "categories": ["kids-family"],
        "missing_core": [], "required_documents": [], "languages": [], **overrides,
    }
    async with database.SessionLocal() as db:
        row = ResourceService(**fields)
        db.add(row)
        await db.commit()
        return row.id


async def _ref(listing_id: str) -> str:
    row = await _listing(listing_id)
    return f"{row.source}:{row.source_record_id}"


async def test_a_listing_the_record_names_is_merged_into_the_camp():
    theirs = await _other_listing(phone="856-555-0199")
    record = _record(merges=[await _ref(theirs)])
    assert (await _load([record]))["merged"] == 1
    d = await _details(record["key"])
    assert d is not None and d.resource_service_id != theirs
    merged = await _listing(theirs)
    assert (merged.status, merged.merged_into_id) == ("merged", d.resource_service_id)
    # Its own page answers with the camp, which quotes the state's record.
    async with _client() as client:
        body = (await client.get(f"/resources/{theirs}")).json()
        assert body["id"] == d.resource_service_id and body["name"] == record["program_name"]
        assert [(o["source"], o["name"]) for o in body["other_records"]] == [("childcarenj", merged.name)]
        assert body["other_records"][0]["description"] == "Licensed youth camp. Accepts state child care assistance (CCAP)."
        assert body["other_records"][0]["source_url"]
        ids = [i["id"] for i in (await client.post("/camps/search", json={"box": BOX})).json()["items"]]
    assert d.resource_service_id in ids and theirs not in ids
    # Nothing to do on the next load.
    again = await _load([record])
    assert (again["unchanged"], again["merged"], again["unmerged"]) == (1, 0, 0)


async def test_a_record_the_source_stopped_listing_is_not_quoted():
    theirs = await _other_listing(last_seen_at=datetime.now(UTC) - timedelta(days=60))
    record = _record(merges=[await _ref(theirs)])
    await _load([record])
    async with _client() as client:
        assert (await client.get(f"/resources/{theirs}")).json()["other_records"] == []


async def test_one_of_our_duplicates_is_merged_and_its_reminders_move():
    kept, dropped = _record(), _record()
    await _load([kept, dropped])
    old = await _details(dropped["key"])
    async with _client() as client:
        _, _, headers = await _register(client)
        assert (await client.put(f"/camps/reminders/{old.resource_service_id}", headers=headers)).status_code == 204
    await _load([{**kept, "merges": [f"camps:{dropped['key']}"]}])
    new = await _details(kept["key"])
    assert await _details(dropped["key"]) is None
    gone = await _listing(old.resource_service_id)
    assert (gone.status, gone.merged_into_id) == ("merged", new.resource_service_id)
    async with database.SessionLocal() as db:
        moved = select(CampReminder.resource_service_id).where(
            CampReminder.resource_service_id.in_([old.resource_service_id, new.resource_service_id])
        )
        assert (await db.execute(moved)).scalars().all() == [new.resource_service_id]


async def test_a_listing_no_longer_named_goes_back_to_its_source():
    theirs = await _other_listing()
    record = _record(merges=[await _ref(theirs)])
    await _load([record])
    assert (await _load([{**record, "merges": []}]))["unmerged"] == 1
    row = await _listing(theirs)
    assert (row.status, row.merged_into_id) == ("active", None)


async def test_a_listing_its_provider_keeps_or_a_reviewer_hid_is_never_merged():
    claimed = await _other_listing(provider_owned_fields=["phone"])
    hidden = await _other_listing(status="hidden")
    record = _record(merges=[await _ref(claimed), await _ref(hidden)])
    summary = await _load([record])
    assert summary["merged"] == 0 and summary["merge_skipped"] == [await _ref(claimed)]
    assert (await _listing(claimed)).status == "active" and (await _listing(hidden)).status == "hidden"


async def test_a_merged_listing_a_reviewer_hides_stays_hidden():
    theirs = await _other_listing()
    record = _record(merges=[await _ref(theirs)])
    await _load([record])
    async with database.SessionLocal() as db:
        await db.execute(update(ResourceService).where(ResourceService.id == theirs).values(status="hidden"))
        await db.commit()
    for merges in (record["merges"], []):
        await _load([{**record, "merges": merges}])
        assert (await _listing(theirs)).status == "hidden"


async def test_details_once_put_on_another_sources_listing_move_to_our_own():
    """The first loader attached a record to a listing with a matching name."""
    theirs = await _other_listing()
    record = _record()
    async with database.SessionLocal() as db:
        details = CampDetails(resource_service_id=theirs, source_key=record["key"])
        details.assign(camps.details(record))
        details.content_hash = camps.record_hash(record)
        db.add(details)
        await db.commit()
    await _load([record])
    d = await _details(record["key"])
    assert d is not None and d.resource_service_id != theirs
    assert (await _listing(d.resource_service_id)).source == camps.SOURCE
    assert (await _listing(theirs)).status == "active"


async def test_a_look_alike_is_reported_and_left_alone():
    tag = uuid.uuid4().hex[:8]
    alike = await _other_listing(name=f"0000 Sunny Camp {tag}", organization_name=f"0000 Sunny Camp {tag}")
    record = _record(organization=f"0000 Sunny Camp {tag}", program_name="Summer Camp")
    summary = await _load([record])
    ref = await _ref(alike)
    assert any(ref in line and record["key"] in line for line in summary["possible_duplicates"])
    assert (await _listing(alike)).status == "active"


def test_names_match_without_asides_or_on_their_first_words():
    ours = camps._keys("Camp Creek Run (Project HEAL @ Camp Creek Run)", None)
    assert camps._same_name(ours, camps._keys("Camp Creek Run"))
    assert camps._same_name(camps._keys("Deptford Eventure Center"), camps._keys("Deptford Eventure Center-Camp Eventure"))
    assert not camps._same_name(camps._keys("YMCA"), camps._keys("YMCA Camp Ockanickon"))
    assert not camps._same_name(camps._keys("Life Time Mount Laurel"), camps._keys("Life Time Fitness Camp"))
    # A name any camp could have says nothing.
    assert not camps._same_name(camps._keys("Summer Camp"), camps._keys("Summer Camp - Barrington"))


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
