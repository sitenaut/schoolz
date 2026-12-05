import os
import uuid

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import database
from local_events import pipeline
from local_events.billz_import import plan_import
from local_events.sources.base import RawEvent, Source
from main import app
from models import LocalEvent, ScheduledJob
from scheduler.jobs import local_events_refresh
from tests.test_students import _make_admin, _register

pytestmark = pytest.mark.anyio


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _utc(*a):
    return datetime(*a, tzinfo=UTC)


# ---- billz import -------------------------------------------------------------


def test_plan_import_accepts_params_job_and_job_list():
    params = {"ical_sources": [{"name": "lib", "url": "https://x/cal.ics"}]}
    [job], skipped = plan_import(json.dumps(params))
    assert job["kind"] == "local_events.refresh" and job["params"] == params and not skipped

    billz_job = {"kind": "events.refresh", "name": "Local events", "cron_expr": "0 */3 * * *", "timezone": "America/New_York", "enabled": False, "params": params}
    plaid = {"kind": "plaid.sync", "name": "Plaid", "cron_expr": "0 * * * *", "params": {}}
    jobs, skipped = plan_import(json.dumps([billz_job, plaid]))
    assert [(j["name"], j["cron_expr"], j["enabled"]) for j in jobs] == [("Local events", "0 */3 * * *", False)]
    assert skipped == [{"name": "Plaid", "reason": "kind 'plaid.sync' has no schoolz equivalent"}]

    with pytest.raises(ValueError):
        plan_import("{not json")


async def test_import_endpoint_is_admin_only_and_idempotent():
    run = uuid.uuid4().hex[:8]
    params = {"rss_sources": [{"name": f"feed-{run}", "url": f"https://example.com/{run}.xml"}]}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        admin = await _register(client, f"imp_{run}@example.com", f"imp_{run}")
        user = await _register(client, f"u_{run}@example.com", f"u_{run}")
        await _make_admin(f"imp_{run}@example.com")
        body = {"text": json.dumps({"kind": "events.refresh", "name": f"billz {run}", "cron_expr": "0 */3 * * *", "params": params})}
        assert (await client.post("/scheduled-jobs/import-billz", json=body, headers=auth(user))).status_code == 403
        first = (await client.post("/scheduled-jobs/import-billz", json=body, headers=auth(admin))).json()
        assert [j["name"] for j in first["created"]] == [f"billz {run}"]
        second = (await client.post("/scheduled-jobs/import-billz", json=body, headers=auth(admin))).json()
        assert second["created"] == [] and second["skipped"][0]["reason"].startswith("same sources")
        bad = await client.post("/scheduled-jobs/import-billz", json={"text": "nope"}, headers=auth(admin))
        assert bad.status_code == 400


# ---- pipeline + job ------------------------------------------------------------


class _FakeSource(Source):
    def __init__(self, name, events=None, fail=False):
        self.name = name
        self._events = events or []
        self._fail = fail

    async def fetch(self):
        if self._fail:
            raise RuntimeError("boom")
        return self._events


def _raw(source, sid, title, start, venue="Cherry Hill Library", **kw):
    return RawEvent(source=source, source_event_id=sid, title=title, start_time=start, venue_name=venue, **kw)


async def test_refresh_upserts_dedupes_across_sources_and_warns_on_failure():
    run = uuid.uuid4().hex[:8]
    a, b = f"src_a_{run}", f"src_b_{run}"
    start = _utc(2031, 5, 3, 15)
    sources = [
        _FakeSource(a, [_raw(a, "1", f"Story Time {run}", start, description="short")]),
        # Same event from a second feed, 10 minutes off, longer description.
        _FakeSource(b, [_raw(b, "x", f"Story Time {run}", start.replace(minute=10), description="a much longer description")]),
        _FakeSource(f"dead_{run}", fail=True),
    ]
    async with database.SessionLocal() as db:
        with patch("local_events.pipeline._build_sources", return_value=sources):
            result = await local_events_refresh.run(db, {})
            again = await local_events_refresh.run(db, {})
        rows = (await db.execute(select(LocalEvent).where(LocalEvent.title == f"Story Time {run}"))).scalars().all()
    assert result.startswith("WARNING[local_event_source_failed]") and f"dead_{run}" in result
    summary = json.loads(result.split(": ", 1)[1].split(": ", 1)[1])
    assert f"dead_{run}" in summary["errors"]  # the reason, not just -1
    assert again.startswith("WARNING")
    [row] = rows
    assert row.source == a and row.description == "a much longer description"
    assert "library" in row.categories and "kids" not in row.categories


async def test_run_summary_logs_each_mapping_as_one_field(caplog):
    # Loki makes every key of a nested dict its own structured-metadata field
    # and refuses a line with more than 128; with ~100 sources the summary
    # line was dropped on every run.
    caplog.set_level(logging.INFO, logger="local_events.pipeline")
    run = uuid.uuid4().hex[:8]
    sources = [
        _FakeSource(f"ok_{run}", [_raw(f"ok_{run}", "1", f"Craft Fair {run}", _utc(2031, 5, 3, 15))]),
        _FakeSource(f"dead_{run}", fail=True),
    ]
    async with database.SessionLocal() as db:
        with patch("local_events.pipeline._build_sources", return_value=sources):
            summary = await pipeline.run_pipeline(db, {})
    [record] = [r for r in caplog.records if r.getMessage() == "events_pipeline_complete"]
    logged = {k: getattr(record, k) for k in summary}
    assert not any(isinstance(v, dict) for v in logged.values())
    assert {k: json.loads(v) if isinstance(summary[k], dict) else v for k, v in logged.items()} == summary
    assert summary["per_source"] == {f"ok_{run}": 1, f"dead_{run}": -1}


async def test_seeded_refresh_job_exists():
    # Filtered by name, not just kind: the community-theatre job (0063) is a
    # second row of the same "local_events.refresh" kind, so an unordered
    # .first() on kind alone isn't guaranteed to land on the default job.
    async with database.SessionLocal() as db:
        job = (
            await db.execute(select(ScheduledJob).where(ScheduledJob.name == "Local events refresh"))
        ).scalars().first()
    assert job is not None and "evvnt_sources" in job.params and job.params["gcal_sources"] == []


# ---- read API ------------------------------------------------------------------


async def test_local_events_api_is_public_and_filters():
    run = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        db.add_all(
            [
                LocalEvent(source=f"s1_{run}", source_event_id="1", title=f"Free concert {run}", start_time=_utc(2031, 6, 1, 23), is_free=True, categories=["music", "free"], venue_name="Croft Farm"),
                LocalEvent(source=f"s1_{run}", source_event_id="2", title=f"Paid play {run}", start_time=_utc(2031, 6, 2, 23), is_free=False, categories=["arts"]),
                LocalEvent(source=f"s2_{run}", source_event_id="3", title=f"July fair {run}", start_time=_utc(2031, 7, 4, 16), categories=["outdoor"]),
            ]
        )
        await db.commit()
    rng = {"start": "2031-06-01T04:00:00Z", "end": "2031-07-01T03:59:59Z"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

        async def titles(**extra):
            # No auth header - anonymous access, same as every other public read.
            res = await client.get("/local-events", params={**rng, "q": run, **extra})
            assert res.status_code == 200, res.text
            return {i["title"] for i in res.json()["items"]}

        assert await titles() == {f"Free concert {run}", f"Paid play {run}"}
        assert await titles(is_free="true") == {f"Free concert {run}"}
        assert await titles(categories="arts,outdoor") == {f"Paid play {run}"}
        assert await titles(q=f"{run} croft") == {f"Free concert {run}"}
        assert await titles(source=f"s2_{run}") == set()

        facets = (await client.get("/local-events/facets", params=rng)).json()
        assert {"value": f"s1_{run}", "count": 2} in facets["sources"]
        assert any(c["value"] == "music" for c in facets["categories"])


async def test_one_event_by_id_is_public():
    run = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        event = LocalEvent(source=f"one_{run}", source_event_id="1", title=f"Story time {run}", start_time=_utc(2031, 6, 1, 14), categories=["kids"], venue_name="Library")
        db.add(event)
        await db.commit()
        event_id = event.id
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get(f"/local-events/{event_id}")
        assert res.status_code == 200, res.text
        assert res.json()["title"] == f"Story time {run}" and res.json()["categories"] == ["kids"] and res.json()["miles"] is None
        assert (await client.get(f"/local-events/{uuid.uuid4()}")).status_code == 404
        # /facets is its own route, not an id.
        assert "sources" in (await client.get("/local-events/facets")).json()


def test_dpcalendar_source_adds_a_date_window_unless_the_url_has_one():
    from datetime import date

    from local_events.sources.json_api import JsonApiSource

    base = "https://evesham-nj.org/index.php?option=com_dpcalendar&view=events&format=raw"
    src = JsonApiSource(name="e", url=base, parser="dpcalendar")
    assert src.request_url(date(2026, 9, 22)) == base + "&date-start=2026-09-22&date-end=2026-12-21"
    assert JsonApiSource(name="e", url=base + "&date-start=2026-01-01", parser="dpcalendar").request_url() == base + "&date-start=2026-01-01"
    assert JsonApiSource(name="e", url=base).request_url() == base


async def test_revize_source_reads_a_bare_root_array_and_decodes_the_description():
    from local_events.sources.json_api import JsonApiSource

    payload = [
        {
            "title": "Easter Egg Hunt",
            "start": "2031-04-13T11:00:00",
            "end": "2031-04-13T12:00:00",
            "url": "https://www.facebook.com/share/1KJSsjLU5J/",
            "location": "Merchantville Community Center",
            "desc": "%3Cdiv%3EHop%20on%20over%3C%2Fdiv%3E",
            "id": "9",
        }
    ]

    class _FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **kw):
            return _FakeResponse()

    with patch("local_events.sources.json_api.httpx.AsyncClient", return_value=_FakeClient()):
        src = JsonApiSource(
            name="merchantville",
            url="https://merchantvillenj.gov/_assets_/plugins/revizeCalendar/calendar_data_handler.php",
            data_path="",
            description_field="desc",
            location_field="location",
            parser="revize",
        )
        events = await src.fetch()

    assert len(events) == 1
    assert events[0].venue_name == "Merchantville Community Center"
    assert events[0].description == "Hop on over"


async def test_removing_a_source_or_job_removes_its_events_unless_another_job_lists_it():
    run = uuid.uuid4().hex[:8]
    only_a, shared, only_b = f"only_a_{run}", f"shared_{run}", f"only_b_{run}"

    def params(*names):
        return {"ical_sources": [{"name": n, "url": f"https://example.com/{n}.ics"} for n in names]}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        admin = await _register(client, f"pr_{run}@example.com", f"pr_{run}")
        await _make_admin(f"pr_{run}@example.com")

        async def create(name, p):
            body = {"kind": "local_events.refresh", "name": name, "cron_expr": "0 */6 * * *", "params": p}
            res = await client.post("/scheduled-jobs", json=body, headers=auth(admin))
            assert res.status_code == 201, res.text
            return res.json()["id"]

        job_a = await create(f"A {run}", params(only_a, shared))
        job_b = await create(f"B {run}", params(shared, only_b))
        async with database.SessionLocal() as db:
            for i, src in enumerate((only_a, shared, only_b)):
                db.add(LocalEvent(source=src, source_event_id=str(i), title=f"{src} event", start_time=_utc(2031, 1, 1 + i, 15)))
            await db.commit()

        async def sources_left():
            async with database.SessionLocal() as db:
                rows = (await db.execute(select(LocalEvent.source).where(LocalEvent.source.in_([only_a, shared, only_b])))).scalars().all()
            return set(rows)

        # Disabling keeps everything.
        assert (await client.patch(f"/scheduled-jobs/{job_a}", json={"enabled": False}, headers=auth(admin))).status_code == 200
        assert await sources_left() == {only_a, shared, only_b}

        # Deleting A drops only_a; shared survives because B still lists it.
        assert (await client.delete(f"/scheduled-jobs/{job_a}", headers=auth(admin))).status_code == 204
        assert await sources_left() == {shared, only_b}

        # Editing B to drop `shared` removes its events too.
        assert (await client.patch(f"/scheduled-jobs/{job_b}", json={"params": params(only_b)}, headers=auth(admin))).status_code == 200
        assert await sources_left() == {only_b}


@pytest.mark.anyio
async def test_gcal_bare_ids_get_group_suffix_and_one_dead_calendar_doesnt_sink_the_rest(monkeypatch):
    from local_events.sources.base import RawEvent
    from local_events.sources.gcal import GoogleCalendarSource

    src = GoogleCalendarSource("phila_gov", ["mayor@gmail.com", "6kfp8odc1an5o5sl874rr3hhck", "dead@gmail.com"], "key")
    assert src.calendar_ids[1] == "6kfp8odc1an5o5sl874rr3hhck@group.calendar.google.com"

    async def fake_fetch(client, cal_id):
        if cal_id == "dead@gmail.com":
            raise RuntimeError("Google Calendar API returned HTTP 404 for calendar 'dead@gmail.com'")
        return [RawEvent(source="phila_gov", source_event_id=cal_id, title=cal_id, start_time=datetime(2031, 6, 1, tzinfo=UTC))]

    monkeypatch.setattr(src, "_fetch_calendar", fake_fetch)
    events = await src.fetch()
    assert len(events) == 2
    assert len(src.partial_failures) == 1 and "dead@gmail.com" in src.partial_failures[0]

    # Every calendar failing is still a failed source.
    only_dead = GoogleCalendarSource("x", ["dead@gmail.com"], "key")
    monkeypatch.setattr(only_dead, "_fetch_calendar", fake_fetch)
    with pytest.raises(RuntimeError):
        await only_dead.fetch()


@pytest.mark.parametrize(
    "title, description, expect, reject",
    [
        # The Philadelphia School's rows: bare instrument titles, "Lessons" only in the description.
        ("Cello", "Lessons will be scheduled on a first-come, first-served basis.", {"classes-&-lessons"}, {"sports", "arts"}),
        ("Intro to Watercolor Class", None, {"classes-&-lessons"}, set()),
        ("CPR Training", None, {"classes-&-lessons"}, {"exercise"}),
        ("Personal Training at the Y", None, {"classes-&-lessons", "exercise"}, set()),
        ("Adult Education Course: Spanish I", None, {"classes-&-lessons"}, set()),
        # Not classes.
        ("A world-class jazz trio", None, set(), {"classes-&-lessons"}),
        ("Class of 2027 Fundraiser", None, set(), {"classes-&-lessons"}),
        ("Golf Course Cleanup", "Of course, all are welcome.", set(), {"classes-&-lessons"}),
        # The old ungrouped alternations: "brace"/"start"/"party"/"sparkle" matched sports/arts/outdoor.
        ("Brace yourself: start of the party season", "Sparkle and shine", set(), {"sports", "arts", "outdoor"}),
        ("Art in the Park", None, {"arts", "outdoor"}, set()),
        # Volunteer & Give Back, from titles on the prod feeds.
        ("(Y) A Call for Teen Volunteers: Holiday Card Making", None, {"volunteer-&-give-back"}, set()),
        ("Cherry Hill Township Food Drive", None, {"volunteer-&-give-back"}, set()),
        ("Bundle Up Coat Drive", None, {"volunteer-&-give-back"}, set()),
        ("Cruise for Kids Toy Drive", None, {"volunteer-&-give-back"}, set()),
        ("MLK Day of Service", None, {"volunteer-&-give-back"}, set()),
        ("Fire Company Toy Drive at the Volunteer Fire Company", None, {"volunteer-&-give-back"}, set()),
        # Not a call for help: run by volunteers, an organizer's name, a drive that isn't a collection.
        ("(K) Tutor Time", "Free homework help from our trained teen volunteers.", set(), {"volunteer-&-give-back"}),
        ("Pancake Breakfast at the Volunteer Fire Company", None, set(), {"volunteer-&-give-back"}),
        ("Drive-In Movie Night", None, set(), {"volunteer-&-give-back"}),
        ("Turkey Drive Through", None, set(), {"volunteer-&-give-back"}),
    ],
)
def test_keyword_categories(title, description, expect, reject):
    from local_events.normalizer import _infer_categories

    cats = set(_infer_categories(title, description, []))
    assert expect <= cats, cats
    assert not (reject & cats), cats


def test_source_class_categories_fold_into_classes_and_lessons():
    from local_events.normalizer import _infer_categories

    assert "classes-&-lessons" in _infer_categories("Pottery", None, ["classes-/-courses"])


@pytest.mark.parametrize(
    "kwargs, tagged",
    [
        # A paid race whose blurb says "free race photos" isn't a free event.
        ({"price_min": 35.0, "price_max": 35.0}, False),
        ({"price_min": 0.0, "price_max": 45.0, "is_free": False}, False),
        ({"price_min": 0.0}, True),
        ({"is_free": True}, True),
        # No price from the source: the keyword is all there is.
        ({}, True),
        # A source that calls itself free keeps the tag whatever a price says.
        ({"price_min": 5.0, "default_categories": ["free"]}, True),
    ],
)
def test_a_known_price_decides_the_free_category(kwargs, tagged):
    from local_events.normalizer import normalize

    raw = RawEvent(
        source="s", source_event_id="1", title="Turkey Trot 5K", description="Free race photos for all finishers.",
        start_time=datetime(2031, 11, 27, 13, tzinfo=UTC), **kwargs,
    )
    assert ("free" in normalize(raw)["categories"]) is tagged


def test_a_free_price_tags_free_without_the_word():
    from local_events.normalizer import normalize

    raw = RawEvent(source="s", source_event_id="1", title="Training run", start_time=datetime(2031, 6, 1, tzinfo=UTC), price_min=0.0)
    assert "free" in normalize(raw)["categories"]


@pytest.mark.parametrize(
    "description, is_class",
    [
        ("Lessons will be scheduled on a first-come, first-served basis.", True),
        ("Register for the class by Friday.", True),
        ("He has prepared over 800 lessons for online instruction.", False),
        ("Albright began piano lessons at the age of 3.", False),
        ("Over the course of three boisterously received concerts...", False),
    ],
)
def test_class_in_description_needs_signup_wording(description, is_class):
    from local_events.normalizer import _infer_categories

    assert ("classes-&-lessons" in _infer_categories("Evening with the band", description, [])) is is_class


def test_deyra_parses_shadow_dom_template_markup():
    """The schedule now arrives as declarative shadow DOM; BeautifulSoup keeps
    <template> text as TemplateString, which get_text() skips."""
    from datetime import date

    from local_events.sources.deyra_schedule import DeyraScheduleSource

    html = (
        '<html><body><deyra-finder><template shadowrootmode="open"><div data-test="success"><article>'
        '<div class="o:grid"><div class="o:font-sunflower o:font-medium"><span>7:15 AM</span> - <span>8:00 AM</span></div>'
        '<div class="o:h6"><div class="">Lap Swimming</div></div>'
        '<div class="o:typography/regular"><div class="o:mb-1">Lap Pool (6 Lanes)</div></div><div></div></div>'
        '</article></div></template></deyra-finder></body></html>'
    )
    events = DeyraScheduleSource(name="y", url="https://example.test")._parse_day(html, date(2031, 6, 7), "https://example.test")
    assert [(e.title, e.start_time.strftime("%H:%M")) for e in events] == [("Lap Swimming", "07:15")]


@pytest.mark.anyio
async def test_deyra_no_longer_hides_failures(monkeypatch):
    from local_events.sources import deyra_schedule
    from local_events.sources.deyra_schedule import DeyraScheduleSource

    async def boom(*_a, **_k):
        raise RuntimeError("all scraper services failed")

    monkeypatch.setattr(deyra_schedule, "fetch_rendered_html", boom)
    with pytest.raises(RuntimeError):
        await DeyraScheduleSource(name="y", url="https://example.test", days_ahead=2).fetch()

    async def empty_shell(*_a, **_k):
        return "<html><body><deyra-finder></deyra-finder></body></html>", "https://example.test"

    monkeypatch.setattr(deyra_schedule, "fetch_rendered_html", empty_shell)
    src = DeyraScheduleSource(name="y", url="https://example.test", days_ahead=2)
    assert await src.fetch() == []
    assert src.partial_failures == ["2 day(s) rendered but no classes were found in them"]


@pytest.mark.anyio
async def test_scraper_failure_records_the_scrapers_own_reason(monkeypatch):
    """A failed Y day used to record only httpx's "Server error '502 Bad
    Gateway'... MDN link" - the scraper's actual cause was in the response
    body and got thrown away."""
    import httpx

    from local_events.sources import deyra_schedule, scraper

    def handler(request: httpx.Request) -> httpx.Response:
        if "droplet" in str(request.url):
            return httpx.Response(502, text="<html>Bad Gateway</html>")
        return httpx.Response(502, json={"detail": (
            "Failed to fetch https://y.test/?day=1: Page.wait_for_selector: Timeout 40000ms exceeded.\n"
            "Call log:\n  - waiting for locator('[data-test=success]')"
        )})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(scraper.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setenv("LOCAL_EVENTS_SCRAPER_URL", "https://droplet.test")
    monkeypatch.setenv("LOCAL_EVENTS_SCRAPER_KEY", "k")
    monkeypatch.setenv("SCRAPER_URL", "http://scraper.test")
    monkeypatch.setenv("SCRAPER_API_KEY", "k")

    good_day = {"n": 0}
    real_fetch = deyra_schedule.fetch_rendered_html

    async def first_day_ok(url, **kw):
        good_day["n"] += 1
        if good_day["n"] == 1:
            return "<html></html>", url
        return await real_fetch(url, **kw)

    monkeypatch.setattr(deyra_schedule, "fetch_rendered_html", first_day_ok)
    src = deyra_schedule.DeyraScheduleSource(name="y", url="https://y.test", days_ahead=2)
    await src.fetch()
    failure = src.partial_failures[0]
    assert "https://droplet.test: HTTP 502: <html>Bad Gateway</html>" in failure
    assert "http://scraper.test: HTTP 502: Failed to fetch https://y.test/?day=1: Page.wait_for_selector: Timeout 40000ms exceeded." in failure
    assert "Call log" not in failure and "developer.mozilla.org" not in failure


def test_no_local_events_source_claims_to_be_a_browser():
    # A browser's User-Agent ("... AppleWebKit/537.36 (KHTML, like Gecko)
    # Chrome/126 Safari/537.36"). A request that isn't from a browser names
    # schoolz instead; a site that refuses that goes through the scrapers,
    # whose browser is a real one.
    browser = re.compile(r"AppleWebKit/|like Gecko|Chrome/\d|Safari/\d|Firefox/\d")
    package = Path(__file__).parent.parent / "local_events"
    claims = [
        f"{path.relative_to(package)}:{n}"
        for path in sorted(package.rglob("*.py"))
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if browser.search(line)
    ]
    assert claims == []


def _two_scrapers(monkeypatch, handler):
    import httpx

    from local_events.sources import scraper

    real_client = httpx.AsyncClient
    monkeypatch.setattr(scraper.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setenv("LOCAL_EVENTS_SCRAPER_URL", "https://droplet.test")
    monkeypatch.setenv("LOCAL_EVENTS_SCRAPER_KEY", "k")
    monkeypatch.setenv("SCRAPER_URL", "http://fly.test")
    monkeypatch.setenv("SCRAPER_API_KEY", "k")
    monkeypatch.delenv("RESIDENTIAL_SCRAPER_URL", raising=False)
    return scraper


@pytest.mark.anyio
async def test_a_site_goes_first_to_the_scraper_that_last_answered_it(monkeypatch):
    """runnemedepubliclibrary.org's feed was memory-killed on the droplet on
    every request, then read by Fly: four droplet kills a run, one per try."""
    import httpx

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.host} {json.loads(request.content)['url']}")
        if request.url.host == "droplet.test" and "library.test" in request.content.decode():
            return httpx.Response(502, json={"detail": "Render exceeded the 900MB memory budget and was killed"})
        return httpx.Response(200, json={"html": "<pre>{}</pre>", "fetched_url": "x"})

    scraper = _two_scrapers(monkeypatch, handler)
    for page in (1, 2, 3):
        await scraper.fetch_rendered_html(f"https://library.test/wp-json/tribe/events/v1/events?page={page}")
    await scraper.fetch_rendered_html("https://other.test/events")

    assert calls == [
        "droplet.test https://library.test/wp-json/tribe/events/v1/events?page=1",
        "fly.test https://library.test/wp-json/tribe/events/v1/events?page=1",
        "fly.test https://library.test/wp-json/tribe/events/v1/events?page=2",
        "fly.test https://library.test/wp-json/tribe/events/v1/events?page=3",
        # Another site keeps the usual order.
        "droplet.test https://other.test/events",
    ]


@pytest.mark.anyio
async def test_a_remembered_scraper_that_stops_answering_is_forgotten(monkeypatch):
    import httpx

    calls: list[str] = []
    fly_works = {"yes": True}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "fly.test" and fly_works["yes"]:
            return httpx.Response(200, content=json.dumps({"body": "BEGIN:VCALENDAR"}))
        if request.url.host == "droplet.test" and not fly_works["yes"]:
            return httpx.Response(200, content=json.dumps({"body": "BEGIN:VCALENDAR"}))
        return httpx.Response(200, content=json.dumps({"body": "<title>Just a moment...</title>"}))

    scraper = _two_scrapers(monkeypatch, handler)
    url = "https://town.test/calendar.ics"
    await scraper.fetch_raw_via_scraper(url)
    assert calls == ["droplet.test", "fly.test"]
    fly_works["yes"] = False
    calls.clear()
    await scraper.fetch_raw_via_scraper(url)  # Fly first, now challenged; the droplet answers
    await scraper.fetch_raw_via_scraper(url)
    assert calls == ["fly.test", "droplet.test", "droplet.test"]
