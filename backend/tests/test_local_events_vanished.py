"""An event a site stops listing leaves /local on the next refresh, but only
when the site's whole list came back (Source.listed_until).

Visit South Jersey listed a festival daily for ten weeks, then withdrew it;
the refresh only ever added and updated, so the chatbot still offered it
"tonight" two weeks after the page was gone."""
import os
import uuid

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import select

import database
from local_events import pipeline
from local_events.sources import gcal, tribe
from local_events.sources.base import RawEvent, Source
from local_events.sources.thrillshare import ThrillshareSource
from models import LocalEvent

pytestmark = pytest.mark.anyio

SOON = datetime.now(UTC) + timedelta(days=3)
WINDOW_END = datetime.now(UTC) + timedelta(days=60)


class _Listed(Source):
    """A source whose fetch returns `events`, claiming (or not) a whole list."""

    def __init__(self, name, events, until=WINDOW_END, partial=None):
        self.name = name
        self._events = events
        self._until = until
        self._partial = partial or []

    async def fetch(self):
        self.listed_until = self._until
        self.partial_failures = self._partial
        return self._events


def _raw(source, sid, title, start, venue="Haddonfield Library"):
    return RawEvent(source=source, source_event_id=sid, title=title, start_time=start, venue_name=venue)


def _days(source, run, n, start=SOON):
    return [_raw(source, f"e{i}", f"Event {i} {run}", start + timedelta(days=i)) for i in range(n)]


async def _run(db, *sources):
    with patch("local_events.pipeline._build_sources", return_value=list(sources)):
        return await pipeline.run_pipeline(db, {})


async def _ids(db, source):
    return {r for (r,) in (await db.execute(select(LocalEvent.source_event_id).where(LocalEvent.source == source))).all()}


async def test_a_complete_list_removes_what_it_no_longer_lists_inside_its_window():
    run = uuid.uuid4().hex[:8]
    name = f"vsj_{run}"
    events = _days(name, run, 6)
    later = _raw(name, "later", f"Spring Fair {run}", WINDOW_END + timedelta(days=5))
    async with database.SessionLocal() as db:
        await _run(db, _Listed(name, [*events, later], until=WINDOW_END + timedelta(days=30)))
        assert await _ids(db, name) == {"e0", "e1", "e2", "e3", "e4", "e5", "later"}

        # The site withdraws e1, and its window now stops before "later".
        summary = await _run(db, _Listed(name, [e for e in events if e.source_event_id != "e1"]))
        assert summary["vanished"] == {name: 1}
        assert await _ids(db, name) == {"e0", "e2", "e3", "e4", "e5", "later"}


async def test_a_list_that_may_be_partial_removes_nothing():
    run = uuid.uuid4().hex[:8]
    name = f"rss_{run}"
    events = _days(name, run, 4)
    async with database.SessionLocal() as db:
        await _run(db, _Listed(name, events, until=None))
        # listed_until None: an RSS feed's latest items, a search, a page cap.
        summary = await _run(db, _Listed(name, events[:2], until=None))
        assert "vanished" not in summary
        # Part of the source failed, or it came back empty: nothing either.
        await _run(db, _Listed(name, events[:2], partial=["calendar 2: HTTP 500"]))
        await _run(db, _Listed(name, []))
        assert await _ids(db, name) == {"e0", "e1", "e2", "e3"}


async def test_an_event_another_feed_still_lists_stays():
    run = uuid.uuid4().hex[:8]
    first, other = f"tribe_{run}", f"ical_{run}"
    keep = _raw(first, "fair", f"Holiday Fair {run}", SOON)
    rest = _days(first, run, 3, start=SOON + timedelta(days=1))
    async with database.SessionLocal() as db:
        await _run(db, _Listed(first, [keep, *rest]))
        # The second feed's copy of the fair merges into the first one's row,
        # under the first one's source, and the first site drops it.
        twin = _raw(other, "x", f"Holiday Fair {run}", SOON + timedelta(minutes=10))
        summary = await _run(db, _Listed(first, rest), _Listed(other, [twin], until=None))
        assert "vanished" not in summary
        assert "fair" in await _ids(db, first)


async def test_a_list_missing_most_of_what_was_stored_is_held_back():
    run = uuid.uuid4().hex[:8]
    name = f"lib_{run}"
    events = _days(name, run, 10)
    async with database.SessionLocal() as db:
        await _run(db, _Listed(name, events))
        summary = await _run(db, _Listed(name, events[:4]))
        assert "vanished" not in summary
        assert summary["vanished_held"] == {name: "6 of 10 upcoming events no longer listed; none removed"}
        assert len(await _ids(db, name)) == 10
        # A handful is always believed, even from a small source.
        # (Weeks later, or its events would merge into the ones above.)
        small, later = f"small_{run}", SOON + timedelta(days=20)
        await _run(db, _Listed(small, _days(small, run, 2, start=later)))
        assert (await _run(db, _Listed(small, _days(small, run, 1, start=later))))["vanished"] == {small: 1}


async def test_two_entries_with_one_name_remove_nothing():
    run = uuid.uuid4().hex[:8]
    name = f"dup_{run}"
    events = _days(name, run, 4)
    async with database.SessionLocal() as db:
        await _run(db, _Listed(name, events))
        summary = await _run(db, _Listed(name, events[:2]), _Listed(name, events[2:3]))
        assert "vanished" not in summary
        assert len(await _ids(db, name)) == 4


# ---- each source says when its list is whole ----------------------------------


def _tribe_pages(monkeypatch, pages):
    """Serves `pages` in turn; each but the last links to the next."""
    calls = []

    async def fake_get_json(self, client, url, params):
        calls.append(url)
        n = len(calls) - 1
        nxt = f"https://site.test/page{n + 2}" if n + 1 < len(pages) else None
        return 200, {"events": pages[n], "next_rest_url": nxt}

    monkeypatch.setattr(tribe.TribeEventsSource, "_get_json", fake_get_json)
    return calls


def _tribe_event(i):
    return {"id": i, "title": f"Event {i}", "start_date": "2031-05-03 18:00:00", "end_date": "2031-05-03 20:00:00", "venue": {}}


async def test_tribe_vouches_for_its_window_only_when_it_paged_to_the_end(monkeypatch):
    _tribe_pages(monkeypatch, [[_tribe_event(1)], [_tribe_event(2)]])
    src = tribe.TribeEventsSource("vsj", "https://site.test", days_ahead=60)
    assert len(await src.fetch()) == 2
    today = datetime.now(tribe.ET).date()
    assert src.listed_until == datetime.combine(today + timedelta(days=60), datetime.min.time(), tribe.ET)

    _tribe_pages(monkeypatch, [[_tribe_event(1)], [_tribe_event(2)], [_tribe_event(3)]])
    capped = tribe.TribeEventsSource("vsj", "https://site.test", days_ahead=60, max_pages=2)
    assert len(await capped.fetch()) == 2
    assert capped.listed_until is None


async def test_google_calendar_with_more_than_one_page_does_not_vouch(monkeypatch):
    real = httpx.AsyncClient

    def serve(more):
        def handler(request):
            body = {"summary": "Town", "items": [{"id": "a", "summary": "Parade", "start": {"dateTime": "2031-05-03T10:00:00-04:00"}}]}
            if more:
                body["nextPageToken"] = "p2"
            return httpx.Response(200, json=body)

        monkeypatch.setattr(gcal.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    serve(more=False)
    whole = gcal.GoogleCalendarSource("town", ["town@gmail.com"], "key")
    await whole.fetch()
    assert whole.listed_until is not None

    serve(more=True)
    truncated = gcal.GoogleCalendarSource("town", ["town@gmail.com"], "key")
    await truncated.fetch()
    assert truncated.listed_until is None


async def test_an_apptegy_town_with_a_live_feed_does_not_vouch(monkeypatch):
    async def calendar(self, today):
        return []

    async def live_feed(self):
        return []

    monkeypatch.setattr(ThrillshareSource, "_calendar", calendar)
    monkeypatch.setattr(ThrillshareSource, "_live_feed", live_feed)
    plain = ThrillshareSource("town", "123")
    await plain.fetch()
    assert plain.listed_until is not None
    with_feed = ThrillshareSource("town", "123", live_feed=True, site_url="https://town.test")
    await with_feed.fetch()
    assert with_feed.listed_until is None
