"""Families opening the same school at once share one answer
(school_page_cache.py)."""
import asyncio

import pytest
from fastapi.routing import iter_route_contexts
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, update
from sqlalchemy.exc import TimeoutError as PoolTimeout

import database
import main
import school_page_cache
from models import School
from services.response_cache import SingleFlightTTLCache

pytestmark = pytest.mark.anyio

SECTIONS = [
    "", "/today", "/staff", "/documents", "/transportation", "/budget", "/sacc", "/lunch-menu", "/newsletters",
    "/content", "/class-years",
]
SIGNED_IN = {"Authorization": "Bearer not-a-token"}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as c:
        yield c


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(
        school_page_cache,
        "CACHE",
        SingleFlightTTLCache(ttl_s=60, stale_s=0, error_stale_s=600, clock=clock, sizeof=school_page_cache.CACHE._sizeof),
    )
    return clock


@pytest.fixture
async def school():
    async with database.SessionLocal() as db:
        db.add(School(name="Rush High", slug="rush-high", school_type="high"))
        await db.commit()
    return "rush-high"


async def _rename(name: str) -> None:
    async with database.SessionLocal() as db:
        await db.execute(update(School).where(School.slug == "rush-high").values(name=name))
        await db.commit()


@pytest.fixture
def queries():
    seen: list[str] = []

    def note(conn, cursor, statement, *rest):
        if statement.lstrip().upper().startswith("SELECT"):
            seen.append(statement)

    event.listen(database.engine.sync_engine, "before_cursor_execute", note)
    yield seen
    event.remove(database.engine.sync_engine, "before_cursor_execute", note)


async def _name(client, headers=None) -> str:
    return (await client.get("/schools/rush-high", headers=headers)).json()["name"]


@pytest.mark.parametrize("section", SECTIONS)
async def test_a_stored_section_is_the_same_answer_with_no_database_work(client, clock, school, queries, section):
    fresh = await client.get(f"/schools/{school}{section}", headers=SIGNED_IN)
    first = await client.get(f"/schools/{school}{section}")
    assert queries  # the counter works
    queries.clear()
    again = await client.get(f"/schools/{school}{section}")
    assert queries == []
    assert fresh.status_code == first.status_code == again.status_code == 200
    assert fresh.json() == first.json() == again.json()
    assert again.headers["content-type"] == fresh.headers["content-type"]
    assert again.headers["x-request-id"] != first.headers["x-request-id"]


async def test_visitors_arriving_together_ask_the_database_once(client, clock, school, monkeypatch):
    runs = 0
    ask = school_page_cache.SchoolPageCacheMiddleware._ask

    async def counted(self, *args):
        nonlocal runs
        runs += 1
        return await ask(self, *args)

    monkeypatch.setattr(school_page_cache.SchoolPageCacheMiddleware, "_ask", counted)
    answers = await asyncio.gather(*(client.get(f"/schools/{school}/staff") for _ in range(20)))
    assert [a.status_code for a in answers] == [200] * 20
    assert runs == 1


async def test_an_edit_shows_after_a_minute_and_at_once_to_anyone_signed_in_or_a_renderer(client, clock, school):
    assert await _name(client) == "Rush High"
    await _rename("Rush Regional High")
    assert await _name(client, SIGNED_IN) == "Rush Regional High"
    assert await _name(client, {main.AUTOMATED_HEADER: "1"}) == "Rush Regional High"
    assert await _name(client) == "Rush High"
    clock.now += 61
    assert await _name(client) == "Rush Regional High"


async def test_each_language_and_each_day_has_its_own_answer(client, clock, school, monkeypatch):
    await _name(client)
    await _rename("Rush Regional High")
    assert await _name(client, {"X-Schoolz-Lang": "es"}) == "Rush Regional High"
    assert await _name(client) == "Rush High"
    monkeypatch.setattr(school_page_cache, "_today", lambda: "2099-01-01")
    assert await _name(client) == "Rush Regional High"


async def test_a_missing_school_is_not_remembered_and_a_query_string_is_not_stored(client, clock, school):
    assert (await client.get("/schools/not-here-yet")).status_code == 404
    async with database.SessionLocal() as db:
        db.add(School(name="Not Here Yet", slug="not-here-yet"))
        await db.commit()
    assert (await client.get("/schools/not-here-yet")).status_code == 200

    held = len(school_page_cache.CACHE._entries)
    assert (await client.get(f"/schools/{school}/content?q=picnic")).status_code == 200
    assert (await client.get("/schools/mine")).status_code == 401
    assert len(school_page_cache.CACHE._entries) == held


async def test_a_busy_database_gets_a_recent_answer_but_never_an_old_one(client, clock, school):
    await _name(client)

    async def no_connection():
        raise PoolTimeout("QueuePool limit reached")
        yield  # pragma: no cover - makes this a generator dependency

    main.app.dependency_overrides[database.get_db] = no_connection
    try:
        clock.now += 300
        assert await _name(client) == "Rush High"
        clock.now += 600
        res = await client.get("/schools/rush-high")
    finally:
        main.app.dependency_overrides.pop(database.get_db, None)
    assert res.status_code == 503 and res.headers["Retry-After"] == "2"


async def test_a_stored_answer_is_logged_under_its_route_and_readable_by_the_site(client, clock, school, caplog):
    await client.get(f"/schools/{school}/staff")
    with caplog.at_level("INFO"):
        res = await client.get(f"/schools/{school}/staff", headers={"Origin": "http://localhost:5173"})
    assert res.headers["access-control-allow-origin"] == "http://localhost:5173"
    line = [r for r in caplog.records if r.getMessage() == "http_request"][-1]
    assert (line.route, line.status) == ("/schools/{school_id}/staff", 200)


async def test_every_public_section_of_a_school_is_stored():
    """A new GET under /schools/{school_id} should join _PATH, or be named
    here with the reason it can't."""
    not_stored = set()
    gets = {
        r.path for r in iter_route_contexts(main.app.routes)
        if (r.path or "").startswith("/schools/{school_id}") and "GET" in (r.methods or ())
    }
    assert len(gets) >= 14
    missing = {p for p in gets if not school_page_cache._PATH.fullmatch(p.replace("{school_id}", "x").replace("{grad_year}", "2027"))}
    assert missing == not_stored


async def test_off_for_the_suite_every_request_reads_the_database(client, school):
    assert not school_page_cache.CACHE.enabled
    await _name(client)
    await _rename("Rush Regional High")
    assert await _name(client) == "Rush Regional High"
