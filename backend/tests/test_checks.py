"""Checks: a helper's answer changes one field of one school, only after the
app has tested it, and can be undone."""

import os
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

import database
from main import app
from models import District, ScheduledJob, School, User
from services import checks

pytestmark = pytest.mark.anyio

MENU_PAGE = "https://www.fdmealplanner.com/pages/calendar/?tenantId=9&accountId=91&locationId=426&mealPeriodId=2"


async def _register(client: AsyncClient, prefix: str, *, super_admin: bool = False) -> dict:
    run_id = uuid.uuid4().hex[:8]
    email = f"{prefix}_{run_id}@example.com"
    reg = await client.post("/auth/register", json={"email": email, "username": f"{prefix}_{run_id}", "password": "password123"})
    assert reg.status_code == 201, reg.text
    if super_admin:
        async with database.SessionLocal() as db:
            await db.execute(update(User).where(User.email == email).values(is_admin=True))
            await db.commit()
    return {"authorization": f"Bearer {reg.json()['access_token']}"}


async def _with_role(client: AsyncClient, boss: dict, prefix: str, perms: list[str]) -> dict:
    headers = await _register(client, prefix)
    me = (await client.get("/auth/me", headers=headers)).json()
    role = (await client.post("/admin/roles", headers=boss, json={"name": f"{prefix} {uuid.uuid4().hex[:6]}", "permissions": perms})).json()
    res = await client.put(f"/admin/users/{me['id']}/roles", headers=boss, json={"role_ids": [role["id"]]})
    assert res.status_code == 200, res.text
    return headers


async def _school() -> School:
    tag = uuid.uuid4().hex[:6]
    async with database.SessionLocal() as db:
        district = District(name=f"Maplewood {tag} School District")
        db.add(district)
        await db.flush()
        school = School(name=f"Hawthorne {tag} Elementary School", slug=f"hawthorne-{tag}", district_id=district.id, school_type="elementary")
        db.add(school)
        await db.commit()
        await db.refresh(school)
        return school


async def _fresh(school_id: str) -> School:
    async with database.SessionLocal() as db:
        return (await db.execute(select(School).where(School.id == school_id))).scalar_one()


def _site_says(monkeypatch, account_name: str | None, *, found: bool = True):
    """Stand in for the menu site: what it calls the ids, and a week of lunches."""
    asked = []

    async def fetch_preview(client, location, meal_period_id, start, end):
        asked.append(location)
        if not found:
            return None
        monday = datetime.now(ZoneInfo("America/New_York")).date() + timedelta(days=1)
        return {"account_name": account_name, "menu_name": "K-5 Lunch", "grades": None, "days": {monday: "Chicken Tenders", monday + timedelta(days=1): "Pasta"}}

    monkeypatch.setattr(checks.fdmealplanner, "fetch_preview", fetch_preview)
    return asked


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def test_an_answer_is_the_three_numbers_or_the_menu_pages_address():
    assert checks.parse_fd_answer("9/91/426") == "9/91/426"
    assert checks.parse_fd_answer(" 9 / 91 / 426 ") == "9/91/426"
    assert checks.parse_fd_answer(MENU_PAGE) == "9/91/426"
    # Order in the address doesn't matter, nor does the case of the names.
    assert checks.parse_fd_answer("https://www.fdmealplanner.com/#menu/x?locationid=426&ACCOUNTID=91&tenantId=9") == "9/91/426"
    assert checks.parse_fd_answer("https://www.fdmealplanner.com/#menu/mp/maplewood") is None
    assert checks.parse_fd_answer("the elementary one") is None
    # A number that merely ends in one of the names is not it.
    assert checks.parse_fd_answer("https://x.example/?mytenantId=9&accountId=91&locationId=426") is None


async def test_the_sites_name_counts_when_it_names_the_school_or_its_district():
    school = await _school()
    async with database.SessionLocal() as db:
        district = await db.get(District, school.district_id)
    assert checks.names_agree(school.name, school, district)
    assert checks.names_agree("Maplewood Public Schools", school, district)
    assert not checks.names_agree("Riverton Elementary School", school, district)
    # "Elementary School" is in every name: it says nothing about which one.
    assert not checks.names_agree("Elementary School", school, district)
    assert not checks.names_agree(None, school, district)


async def test_a_helper_answers_a_check_and_only_that(client, monkeypatch):
    boss = await _register(client, "boss", super_admin=True)
    helper = await _with_role(client, boss, "helper", ["checks.manage"])
    school = await _school()
    asked = _site_says(monkeypatch, school.name)

    # Opening a check is an admin's: the helper answers what they are asked.
    body = {"kind": "fd_menu", "school": school.slug, "note": "Pomptonian runs the menus.", "issue_url": "https://github.com/example/checks/issues/1"}
    assert (await client.post("/admin/checks", headers=helper, json=body)).status_code == 403
    opened = await client.post("/admin/checks", headers=boss, json=body)
    assert opened.status_code == 201, opened.text
    check = opened.json()
    assert check["status"] == "open" and check["school"]["name"] == school.name and check["question"]
    assert (await client.post("/admin/checks", headers=boss, json=body)).status_code == 409

    listed = (await client.get("/admin/checks", headers=helper)).json()
    assert check["id"] in [c["id"] for c in listed]

    tried = (await client.post(f"/admin/checks/{check['id']}/test", headers=helper, json={"answer": MENU_PAGE})).json()
    assert tried["ok"] and tried["location"] == "9/91/426" and tried["names_agree"]
    assert tried["account_name"] == school.name and [d["items"] for d in tried["days"]] == ["Chicken Tenders", "Pasta"]
    assert (await _fresh(school.id)).fdmealplanner_location is None  # a test saves nothing

    saved = await client.post(f"/admin/checks/{check['id']}/answer", headers=helper, json={"answer": MENU_PAGE, "note": "Shares it with the other elementary."})
    assert saved.status_code == 200, saved.text
    done = saved.json()
    assert done["status"] == "applied" and done["answered_by"].startswith("helper_")
    assert done["before"] == {"fdmealplanner_location": None} and done["after"] == {"fdmealplanner_location": "9/91/426"}
    assert done["evidence"]["account_name"] == school.name and done["answer_note"] == "Shares it with the other elementary."
    assert asked[-1] == ("9", "91", "426")  # the save tested it again itself

    after = await _fresh(school.id)
    assert after.fdmealplanner_location == "9/91/426" and after.fdmealplanner_job_id
    async with database.SessionLocal() as db:
        job = await db.get(ScheduledJob, after.fdmealplanner_job_id)
        boss_id = (await client.get("/auth/me", headers=boss)).json()["id"]
        assert job.kind == "fdmealplanner_menu.scan" and job.owner_user_id == boss_id  # not the helper's to lose

    # Nothing else is theirs: not the school, not a second answer, not an undo.
    assert (await client.patch(f"/schools/{school.id}", headers=helper, json={"website_url": "https://example.com"})).status_code == 403
    assert (await client.post(f"/admin/checks/{check['id']}/answer", headers=helper, json={"answer": "1/2/3"})).status_code == 409
    assert (await client.post(f"/admin/checks/{check['id']}/revert", headers=helper)).status_code == 403


async def test_an_answer_the_site_names_for_somewhere_else_waits_for_an_admin(client, monkeypatch):
    boss = await _register(client, "boss", super_admin=True)
    helper = await _with_role(client, boss, "helper", ["checks.manage"])
    school = await _school()
    _site_says(monkeypatch, "Riverton Elementary School")
    check = (await client.post("/admin/checks", headers=boss, json={"kind": "fd_menu", "school": school.id})).json()

    waiting = (await client.post(f"/admin/checks/{check['id']}/answer", headers=helper, json={"answer": "9/91/426"})).json()
    assert waiting["status"] == "waiting" and waiting["evidence"]["names_agree"] is False
    assert (await _fresh(school.id)).fdmealplanner_location is None
    assert (await client.post(f"/admin/checks/{check['id']}/approve", headers=helper)).status_code == 403

    approved = (await client.post(f"/admin/checks/{check['id']}/approve", headers=boss)).json()
    assert approved["status"] == "applied"
    assert (await _fresh(school.id)).fdmealplanner_location == "9/91/426"


async def test_an_answer_the_site_has_no_menu_for_is_refused(client, monkeypatch):
    boss = await _register(client, "boss", super_admin=True)
    school = await _school()
    _site_says(monkeypatch, None, found=False)
    check = (await client.post("/admin/checks", headers=boss, json={"kind": "fd_menu", "school": school.id})).json()

    tried = (await client.post(f"/admin/checks/{check['id']}/test", headers=boss, json={"answer": "9/91/999"})).json()
    assert tried["ok"] is False and "no lunch menu" in tried["problem"]
    not_ids = (await client.post(f"/admin/checks/{check['id']}/test", headers=boss, json={"answer": "https://www.fdmealplanner.com/"})).json()
    assert not_ids["ok"] is False and "three numbers" in not_ids["problem"]

    refused = await client.post(f"/admin/checks/{check['id']}/answer", headers=boss, json={"answer": "9/91/999"})
    assert refused.status_code == 422 and "no lunch menu" in refused.json()["detail"]
    assert (await _fresh(school.id)).fdmealplanner_location is None
    assert (await client.get("/admin/checks", headers=boss, params={"status_in": "open"})).json()[0]["status"] == "open"


async def test_an_answer_can_be_undone_unless_the_school_was_edited_since(client, monkeypatch):
    boss = await _register(client, "boss", super_admin=True)
    school = await _school()
    _site_says(monkeypatch, school.name)
    ran = []

    async def run_job_now(job_id):
        ran.append(job_id)

    monkeypatch.setattr("scheduler.runner.run_job_now", run_job_now)
    check = (await client.post("/admin/checks", headers=boss, json={"kind": "fd_menu", "school": school.id})).json()
    await client.post(f"/admin/checks/{check['id']}/answer", headers=boss, json={"answer": "9/91/426"})
    assert ran == []  # a new scan job runs by itself

    undone = (await client.post(f"/admin/checks/{check['id']}/revert", headers=boss)).json()
    assert undone["status"] == "open" and undone["reverted_at"]
    assert (await _fresh(school.id)).fdmealplanner_location is None

    # Answered again: the scan job is already there, so it is run for the new menu.
    again = (await client.post(f"/admin/checks/{check['id']}/answer", headers=boss, json={"answer": "9/91/427"})).json()
    assert again["status"] == "applied" and again["reverted_at"] is None
    assert ran == [(await _fresh(school.id)).fdmealplanner_job_id]

    assert (await client.patch(f"/schools/{school.id}", headers=boss, json={"fdmealplanner_location": "9/91/500"})).status_code == 200
    refused = await client.post(f"/admin/checks/{check['id']}/revert", headers=boss)
    assert refused.status_code == 409
    assert (await _fresh(school.id)).fdmealplanner_location == "9/91/500"


async def test_couldnt_find_it_keeps_the_note_and_can_be_sent_back(client, monkeypatch):
    boss = await _register(client, "boss", super_admin=True)
    helper = await _with_role(client, boss, "helper", ["checks.manage"])
    viewer = await _with_role(client, boss, "viewer", ["checks.view"])
    school = await _school()
    _site_says(monkeypatch, school.name)
    check = (await client.post("/admin/checks", headers=boss, json={"kind": "fd_menu", "school": school.id})).json()

    # Seeing the queue is not answering it.
    assert (await client.get("/admin/checks", headers=viewer)).status_code == 200
    assert (await client.post(f"/admin/checks/{check['id']}/test", headers=viewer, json={"answer": "9/91/426"})).status_code == 403
    assert (await client.post(f"/admin/checks/{check['id']}/cant-find", headers=viewer, json={"note": "Looked."})).status_code == 403

    assert (await client.post(f"/admin/checks/{check['id']}/cant-find", headers=helper, json={"note": ""})).status_code == 422
    stuck = (await client.post(f"/admin/checks/{check['id']}/cant-find", headers=helper, json={"note": "The district's menu link is a PDF, not FD MealPlanner."})).json()
    assert stuck["status"] == "cant_find" and "PDF" in stuck["answer_note"]

    # Found after all: a "couldn't find it" can still be answered.
    found = (await client.post(f"/admin/checks/{check['id']}/answer", headers=helper, json={"answer": "9/91/426"})).json()
    assert found["status"] == "applied"

    other = await _school()
    second = (await client.post("/admin/checks", headers=boss, json={"kind": "fd_menu", "school": other.id})).json()
    assert (await client.post(f"/admin/checks/{second['id']}/close", headers=helper)).status_code == 403
    assert (await client.post(f"/admin/checks/{second['id']}/close", headers=boss)).json()["status"] == "closed"
    assert (await client.post(f"/admin/checks/{second['id']}/test", headers=helper, json={"answer": "9/91/426"})).status_code == 409
    assert (await client.post(f"/admin/checks/{second['id']}/reopen", headers=boss)).json()["status"] == "open"
    assert (await client.post("/admin/checks", headers=boss, json={"kind": "nope", "school": other.id})).status_code == 422
    assert (await client.post("/admin/checks", headers=boss, json={"kind": "fd_menu", "school": "no-such-school"})).status_code == 422
