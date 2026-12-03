"""Localz federal programs (resources/federal.py): SAM.gov listings become
federal_programs rows, USAspending grants become federal_recipients, and a
recipient Localz doesn't list is a reviewer's suggestion, never a listing."""
import os

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

import copy
import uuid

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import database
from main import app
from models import (
    FederalProgram,
    FederalRecipient,
    ResourceOrganization,
    ResourceService,
    Role,
    RolePermission,
    ScheduledJob,
    UserRole,
)
from resources import federal
from resources.federal import refresh_federal
from scheduler.errors import parse_warning
from scheduler.jobs import resources_federal

# As long as a real key, and plainly not one.
KEY = "k" * 40

# The shape of SAM's assistance listing search (open.gsa.gov, "Assistance
# Listings API"), trimmed to the fields the adapter reads.
SNAP = {
    "status": "Active",
    "programId": "abc123",
    "publishedDate": "2026-11-17T05:00:43.615+00:00",
    "assistanceListingId": "10.551",
    "title": "Supplemental Nutrition Assistance Program",
    "popularLongName": "SNAP",
    "federalOrganization": {"department": "DEPARTMENT OF AGRICULTURE", "agency": "FOOD AND NUTRITION SERVICE"},
    "overview": {"objective": "To  help low-income households buy the food they need."},
    "criteriaForApplying": {
        "beneficiary": {"description": "Households that meet income and resource limits.", "types": [{"code": "ET1", "name": "Low Income"}]},
        "applicant": {"description": "State agencies."},
    },
    "financialInformation": {"obligations": [{"assistanceType": {"code": "D001", "name": "Direct Payments for Specified Use"}}]},
    "programWebPage": "https://www.fns.usda.gov/snap",
}


def _location(street, city, county, zip5):
    return {"address_line1": street, "city_name": city, "county_name": county, "state_code": "NJ", "zip5": zip5}


TRI_COUNTY = _location("110 TESTING ST", "TESTVILLE", "CUMBERLAND", "08302")
AWARDS = [
    {
        "Award ID": "02CH010799", "Recipient Name": "TESTVILLE COMMUNITY ACTION AGENCY, INC.", "Recipient UEI": "testuei00001",
        "Award Amount": 1000000.0, "Start Date": "2024-02-01", "End Date": "2029-01-31", "CFDA Number": "93.600",
        "Recipient Location": TRI_COUNTY,
    },
    {
        "Award ID": "STATE-1", "Recipient Name": "HUMAN SERVICES, NEW JERSEY DEPARTMENT OF", "Recipient UEI": "TESTUEI00004",
        "Award Amount": 9e8, "Start Date": "2024-10-01", "End Date": "2026-09-30", "CFDA Number": "93.568",
        "Recipient Location": _location("222 S WARREN ST", "TRENTON", "MERCER", "08608"),
    },
    {
        "Award ID": "X-1", "Recipient Name": "MULTIPLE RECIPIENTS", "Recipient UEI": None, "Award Amount": 5.0,
        "Start Date": "2025-01-01", "End Date": "2025-12-31", "CFDA Number": "10.551", "Recipient Location": {},
    },
    {
        "Award ID": "OTHER-1", "Recipient Name": "SOME RESEARCH LAB", "Recipient UEI": "LAB000000001", "Award Amount": 5.0,
        "Start Date": "2025-01-01", "End Date": "2025-12-31", "CFDA Number": "47.049", "Recipient Location": {},
    },
]
SUBAWARDS = [
    {
        "Sub-Award ID": "S-1", "Sub-Awardee Name": "TESTVILLE COMMUNITY ACTION AGENCY, INC.", "Sub-Recipient UEI": "TESTUEI00001",
        "Sub-Award Date": "2024-11-24", "Sub-Award Amount": 369000.0, "Prime Award ID": "2501NJCOSR",
        "Prime Recipient Name": "COMMUNITY AFFAIRS, NEW JERSEY DEPT OF", "Sub-Recipient Location": TRI_COUNTY,
        "Assistance Listing": {"cfda_number": "93.600", "cfda_program_title": "Head Start"},
    },
    {
        "Sub-Award ID": "S-2", "Sub-Awardee Name": "HEARTHSIDE TEST HOUSING, INC.", "Sub-Recipient UEI": "TESTUEI00002",
        "Sub-Award Date": "2024-10-18", "Sub-Award Amount": 143524.84, "Prime Award ID": "E-22-DC-34-0001",
        "Prime Recipient Name": "COMMUNITY AFFAIRS, NEW JERSEY DEPT OF",
        "Sub-Recipient Location": _location("1880 TESTING AVE", "LAWRENCE TOWNSHIP", "MERCER", "08648"),
        "Assistance Listing": {"cfda_number": "14.231", "cfda_program_title": "Emergency Solutions Grant Program"},
    },
    {
        "Sub-Award ID": "S-3", "Sub-Awardee Name": "HOUSING AUTHORITY OF THE CITY OF TESTVILLE", "Sub-Recipient UEI": "TESTUEI00003",
        "Sub-Award Date": "2025-03-01", "Sub-Award Amount": 1000.0, "Prime Award ID": "P-3",
        "Prime Recipient Name": "COMMUNITY AFFAIRS, NEW JERSEY DEPT OF",
        "Sub-Recipient Location": _location("2021 TESTING ST", "CAMDEN", "CAMDEN", "08105"),
        "Assistance Listing": {"cfda_number": "14.231"},
    },
]


# ---- normalization ----------------------------------------------------------


def test_every_family_program_number_is_well_formed():
    assert len(federal.FAMILY_ALNS) == 30
    assert all(len(aln) == 6 and aln[2] == "." for aln in federal.FAMILY_ALNS)
    assert federal.FAMILY_ALNS["10.646"].startswith("Summer EBT")


def test_a_sam_listing_reads_as_program_columns():
    f = federal.program_fields(SNAP)
    assert f["title"] == "Supplemental Nutrition Assistance Program"
    assert f["popular_name"] == "SNAP"
    assert f["agency"] == "FOOD AND NUTRITION SERVICE"
    assert f["objective"] == "To help low-income households buy the food they need."
    assert f["beneficiary_eligibility"] == "Households that meet income and resource limits."
    assert f["applicant_eligibility"] == "State agencies."
    assert f["assistance_types"] == ["Direct Payments for Specified Use"]
    assert (f["status"], f["website"], f["sam_program_id"]) == ("active", "https://www.fns.usda.gov/snap", "abc123")
    assert federal.program_fields(dict(SNAP, status="Inactive"))["status"] == "inactive"
    # A field SAM sends in another shape is skipped, not a crash.
    assert federal.program_fields({"federalOrganization": "x", "overview": None, "criteriaForApplying": []})["agency"] is None


def test_recipients_fold_grants_and_subgrants_into_one_row_per_recipient_and_program():
    rows = {(r["recipient_key"], r["aln"]): r for r in federal.recipients(AWARDS, SUBAWARDS)}
    head_start = rows[("uei:TESTUEI00001", "93.600")]
    assert head_start["prime_or_sub"] == "both" and head_start["amount"] == 1369000.0
    assert (head_start["period_start"], head_start["period_end"]) == ("2024-02-01", "2029-01-31")
    assert head_start["via"] == ["COMMUNITY AFFAIRS, NEW JERSEY DEPT OF"]
    assert head_start["address"] == {"street": "110 TESTING ST", "city": "Testville", "state": "NJ", "postal_code": "08302"}
    assert head_start["county"] == "Cumberland" and head_start["kind"] == "organization"
    assert rows[("uei:TESTUEI00004", "93.568")]["kind"] == "state"
    assert rows[("uei:TESTUEI00003", "14.231")]["kind"] == "government"
    # Not one of ours, and the redacted aggregate rows, are left out.
    assert not any(aln == "47.049" for _, aln in rows) and not any("MULTIPLE" in r["name"] for r in rows.values())
    assert len(rows) == 4


def test_names_and_addresses_match_the_way_listings_write_them():
    assert federal.match_key("TRI-COUNTY COMMUNITY ACTION AGENCY, INC.") == federal.match_key("Tri-County Community Action Agency")
    assert federal.address_key("110 COHANSEY ST", "08302") == federal.address_key("110 Cohansey Street", "08302-1922")
    assert federal.address_key("110 N. Main St", "08302") == federal.address_key("110 Main Street", "08302")
    assert federal.address_key("PO Box 4", "08302") is None and federal.address_key("110 Main St", None) is None
    assert federal.recipient_kind("STATE OF NEW JERSEY") == "state"
    assert federal.recipient_kind("CAMDEN COUNTY BOARD OF SOCIAL SERVICES") == "government"
    for name in ("CATHOLIC CHARITIES, DIOCESE OF CAMDEN, INC.", "TRI-COUNTY COMMUNITY ACTION AGENCY, INC.", "OCEAN COUNTY YMCA", "BOYS & GIRLS CLUB OF TRENTON"):
        assert federal.recipient_kind(name) == "organization", name
    for name in ("COUNTY OF CAMDEN", "CAMDEN, COUNTY OF", "CAMDEN COUNTY", "TOWNSHIP OF CHERRY HILL", "CAMDEN COUNTY BOARD OF COMMISSIONERS",
                 "HOUSING AUTHORITY OF THE CITY OF CAMDEN", "CHERRY HILL TOWNSHIP BOARD OF EDUCATION", "CITY OF TRENTON."):
        assert federal.recipient_kind(name) == "government", name


# ---- the SAM client keeps the key out of URLs --------------------------------


def _sam(handler) -> federal.SamClient:
    return federal.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


@pytest.mark.anyio
async def test_the_key_goes_in_a_header_never_the_url_and_an_empty_404_means_it_was_refused():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("x-api-key"), request.headers.get("accept")))
        return httpx.Response(404)  # what SAM's gateway gives a bad or expired key

    async with _sam(handler) as sam:
        with pytest.raises(federal.KeyRejected) as info:
            await sam.listing("10.551")
    (url, header, accept), = seen
    assert KEY not in url and "api_key" not in url and "assistanceListingId=10.551" in url and "status=ALL" in url
    assert header == KEY and accept == "application/hal+json"
    assert KEY not in str(info.value) and "api.sam.gov" not in str(info.value)


@pytest.mark.anyio
async def test_a_network_error_names_the_path_not_the_url():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    async with _sam(handler) as sam:
        with pytest.raises(federal.SourceError) as info:
            await sam.listing("10.551")
    assert str(info.value) == "ConnectError on /assistance-listings/v1/search"
    assert info.value.__cause__ is None and info.value.__suppress_context__


@pytest.mark.anyio
async def test_a_number_sam_doesnt_know_is_none_and_a_429_stops_the_run():
    def handler(request: httpx.Request) -> httpx.Response:
        aln = request.url.params["assistanceListingId"]
        if aln == "10.551":
            return httpx.Response(200, json={"totalRecords": 1, "assistanceListingsData": [SNAP]})
        if aln == "99.999":
            return httpx.Response(429)
        return httpx.Response(200, json={"totalRecords": 0, "pageSize": 10, "pageNumber": 1, "totalPages": 0, "assistanceListingsData": []})

    async with _sam(handler) as sam:
        assert (await sam.listing("10.551"))["title"] == SNAP["title"]
        assert await sam.listing("10.646") is None
        with pytest.raises(federal.RateLimited):
            await sam.listing("99.999")


def test_no_key_is_its_own_error():
    with pytest.raises(federal.KeyMissing):
        federal.SamClient("")


# ---- the refresh -------------------------------------------------------------


class FakeSam:
    def __init__(self, listings=None, reject=False):
        self.listings = listings if listings is not None else {"10.551": SNAP}
        self.reject = reject
        self.requests = 0

    async def listing(self, aln):
        self.requests += 1
        if self.reject:
            raise federal.KeyRejected("HTTP 401 on /assistance-listings/v1/search")
        return copy.deepcopy(self.listings.get(aln))


class FakeUsa:
    def __init__(self, awards=AWARDS, subawards=SUBAWARDS, fail=None):
        self.data = {"awards": awards, "subawards": subawards}
        self.fail = fail
        self.requests = 0

    async def page(self, level, alns, start, end, page):
        self.requests += 1
        self.alns = alns
        if level == self.fail:
            raise federal.SourceError(f"HTTP 500 on {federal.USASPENDING_PATH} ({level} page {page})")
        rows = self.data[level]
        # Two pages, to walk the paging.
        half = (len(rows) + 1) // 2
        return copy.deepcopy(rows[:half] if page == 1 else rows[half:]), page == 1


CFG = {"alns": ["10.551", "10.646", "93.600", "93.568", "14.231"]}


async def _run(sam=None, usa=None, cfg=CFG):
    async with database.SessionLocal() as db:
        return await refresh_federal(db, cfg, sam=sam or FakeSam(), usa=usa or FakeUsa())


async def _recipients():
    async with database.SessionLocal() as db:
        return {(r.recipient_key, r.aln): r for r in (await db.execute(select(FederalRecipient))).scalars()}


async def _listed_org(name, street=None, postal=None):
    async with database.SessionLocal() as db:
        org = ResourceOrganization(name=name, name_key=f"test {uuid.uuid4().hex}")
        db.add(org)
        await db.flush()
        if street:
            db.add(ResourceService(source="test", source_record_id=uuid.uuid4().hex, name="Shelter", organization_id=org.id,
                                   organization_name="Some Other Name", address=street, postal_code=postal))
        await db.commit()
        return org.id


@pytest.mark.anyio
async def test_first_run_stores_programs_and_suggests_only_unlisted_organizations():
    hearthside = await _listed_org("Hearthside Test Housing, Inc.")
    summary = await _run()
    assert summary["key"] == "ok" and summary["programs"] == 1 and summary["programs_missing"] == ["10.646", "14.231", "93.568", "93.600"]
    async with database.SessionLocal() as db:
        snap = await db.get(FederalProgram, "10.551")
    assert snap.title == SNAP["title"] and snap.raw["programId"] == "abc123" and snap.status == "active"
    rows = await _recipients()
    assert rows[("uei:TESTUEI00002", "14.231")].organization_id == hearthside
    assert rows[("uei:TESTUEI00002", "14.231")].match_reason == "name"
    assert rows[("uei:TESTUEI00001", "93.600")].organization_id is None
    assert (summary["recipients"], summary["matched"], summary["suggested"]) == (4, 1, 1)
    assert summary["awards"] == len(AWARDS) and summary["subawards"] == len(SUBAWARDS)


@pytest.mark.anyio
async def test_school_meals_are_left_out_of_the_recipient_search():
    usa = FakeUsa()
    await _run(usa=usa, cfg={"alns": ["10.551", "10.553", "10.555", "93.600"]})
    assert usa.alns == ["10.551", "93.600"]


@pytest.mark.anyio
async def test_a_recipient_is_matched_by_its_street_address_too():
    org_id = await _listed_org("Testville Family Place", street="110 Testing Street", postal="08302")
    await _run()
    row = (await _recipients())[("uei:TESTUEI00001", "93.600")]
    assert (row.organization_id, row.match_reason) == (org_id, "address")


@pytest.mark.anyio
async def test_an_unchanged_program_is_not_rewritten_and_a_vanished_one_goes_inactive():
    await _run()
    async with database.SessionLocal() as db:
        first = (await db.get(FederalProgram, "10.551")).fetched_at
    again = await _run()
    assert again["programs_changed"] == 0 and again["programs_new"] == 0
    async with database.SessionLocal() as db:
        assert (await db.get(FederalProgram, "10.551")).fetched_at == first
    await _run(sam=FakeSam(listings={}))
    async with database.SessionLocal() as db:
        assert (await db.get(FederalProgram, "10.551")).status == "inactive"


@pytest.mark.anyio
async def test_a_refused_key_keeps_the_programs_and_still_refreshes_recipients():
    await _run()
    summary = await _run(sam=FakeSam(reject=True))
    assert summary["key"] == "rejected" and summary["recipients"] == 4
    async with database.SessionLocal() as db:
        assert (await db.get(FederalProgram, "10.551")).status == "active"


@pytest.mark.anyio
async def test_a_partial_read_writes_no_recipients():
    summary = await _run(usa=FakeUsa(fail="subawards"))
    assert summary["errors"] and not any(key.startswith("uei:TESTUEI") for key, _ in await _recipients())


@pytest.mark.anyio
async def test_a_dismissal_covers_the_recipients_later_programs():
    await _run()
    async with database.SessionLocal() as db:
        row = (await db.execute(select(FederalRecipient).where(FederalRecipient.recipient_key == "uei:TESTUEI00001"))).scalar_one()
        row.review_status = "dismissed"
        await db.commit()
    more = SUBAWARDS + [dict(SUBAWARDS[0], **{"Sub-Award ID": "S-9", "Assistance Listing": {"cfda_number": "93.568"}})]
    await _run(usa=FakeUsa(subawards=more))
    rows = await _recipients()
    assert rows[("uei:TESTUEI00001", "93.568")].review_status == "dismissed"
    assert rows[("uei:TESTUEI00001", "93.600")].review_status == "dismissed"


def _returning(summary):
    async def fake(db, cfg):
        return summary

    return fake


@pytest.mark.anyio
async def test_job_reports_problems_as_coded_warnings(monkeypatch):
    base = {"key": "ok", "programs": 30, "recipients": 400, "errors": []}
    for outcome, code in [
        ({"key": "rejected"}, "resource_key_expired"),
        ({"key": "missing", "programs": 0}, "resource_no_key"),
        ({"key": "rate_limited"}, "resource_rate_limited"),
        ({"errors": ["HTTP 500 on /api/v2/search/spending_by_award/ (awards page 3)"]}, "resource_source_partial"),
        ({"recipients": 0}, "resource_source_empty"),
        ({}, None),
    ]:
        monkeypatch.setattr(resources_federal, "refresh_federal", _returning(dict(base, **outcome)))
        assert parse_warning(await resources_federal.run(None, resources_federal.DEFAULT_PARAMS)) == code


@pytest.mark.anyio
async def test_the_job_is_seeded_weekly():
    async with database.SessionLocal() as db:
        job = (await db.execute(select(ScheduledJob).where(ScheduledJob.kind == "resources.federal"))).scalar_one()
    assert job.cron_expr == "23 5 * * 3" and job.enabled and job.params == resources_federal.DEFAULT_PARAMS


# ---- the reviewer's list -----------------------------------------------------


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _register(client: AsyncClient) -> tuple[str, dict]:
    email = f"federal-{uuid.uuid4().hex[:10]}@example.com"
    res = await client.post("/auth/register", json={"email": email, "username": email.split("@")[0], "password": "Sup3r-secret-pw!"})
    assert res.status_code in (200, 201), res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    me = (await client.get("/auth/me", headers=headers)).json()
    return me["id"], headers


async def _grant(user_id: str, *permissions: str) -> None:
    async with database.SessionLocal() as db:
        role = Role(name=f"test-{uuid.uuid4().hex[:8]}")
        db.add(role)
        await db.flush()
        for p in permissions:
            db.add(RolePermission(role_id=role.id, permission=p))
        db.add(UserRole(user_id=user_id, role_id=role.id))
        await db.commit()


@pytest.mark.anyio
async def test_reviewers_see_unlisted_organizations_and_can_dismiss_one():
    await _listed_org("Hearthside Test Housing, Inc.")
    await _run()
    async with _client() as client:
        assert (await client.get("/admin/resources/federal-recipients")).status_code == 401
        _, guardian = await _register(client)
        assert (await client.get("/admin/resources/federal-recipients", headers=guardian)).status_code == 403
        viewer_id, viewer = await _register(client)
        await _grant(viewer_id, "resources.view")
        ours = {"uei:TESTUEI00001", "uei:TESTUEI00002", "uei:TESTUEI00003", "uei:TESTUEI00004"}

        async def listed(query=""):
            got = (await client.get(f"/admin/resources/federal-recipients{query}", headers=viewer)).json()
            return [s for s in got if s["key"] in ours]

        async def waiting():
            return (await client.get("/admin/resources/onboarding/count", headers=viewer)).json()["suggestions"]

        assert [s["name"] for s in await listed()] == ["TESTVILLE COMMUNITY ACTION AGENCY, INC."]
        tri = (await listed())[0]
        assert tri["programs"] == [{"aln": "93.600", "title": "Head Start"}] and tri["prime_or_sub"] == "both"
        assert tri["county"] == "Cumberland" and tri["via"] == ["COMMUNITY AFFAIRS, NEW JERSEY DEPT OF"]
        assert tri["street"] == "110 TESTING ST" and tri["amount"] == 1369000.0
        assert [s["name"] for s in await listed("?kind=government")] == ["HOUSING AUTHORITY OF THE CITY OF TESTVILLE"]
        # A state agency is never suggested, and a listed organization isn't either.
        assert {s["key"] for s in await listed("?kind=all")} == {"uei:TESTUEI00001", "uei:TESTUEI00003"}
        before = await waiting()
        assert before >= 1

        path = f"/admin/resources/federal-recipients/{tri['key']}"
        assert (await client.patch(path, json={"review_status": "dismissed"}, headers=viewer)).status_code == 403
        reviewer_id, reviewer = await _register(client)
        await _grant(reviewer_id, "resources.view", "resources.manage")
        res = await client.patch(path, json={"review_status": "dismissed"}, headers=reviewer)
        assert res.status_code == 200 and res.json()["review_status"] == "dismissed" and res.json()["reviewed_at"]
        assert await listed() == [] and await waiting() == before - 1
        assert [s["key"] for s in await listed("?state=dismissed")] == [tri["key"]]
        assert (await client.patch(path, json={"review_status": "published"}, headers=reviewer)).status_code == 422
        assert (await client.patch("/admin/resources/federal-recipients/uei:NOPE", json={"review_status": "open"}, headers=reviewer)).status_code == 404
