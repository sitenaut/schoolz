from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict

_ET = ZoneInfo("America/New_York")


def listed_through(last_day: date) -> datetime:
    """`Source.listed_until` for a query whose window ends on `last_day`: the
    start of that day, Eastern. Earlier than the window's real end whichever
    zone the site reads the date in, and whether or not it counts the last
    day, so a boundary misread can only leave an event, never remove one."""
    return datetime.combine(last_day, time.min, _ET)


class RawEvent(BaseModel):
    """A single event as returned by a source adapter, pre-normalization."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    source: str
    source_event_id: str
    title: str
    description: str | None = None
    start_time: datetime
    end_time: datetime | None = None
    all_day: bool = False
    venue_name: str | None = None
    venue_address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    url: str | None = None
    image_url: str | None = None
    price_min: float | None = None
    price_max: float | None = None
    is_free: bool | None = None
    default_categories: list[str] = []
    raw: dict[str, Any] = {}
    # Set when a source knows this event belongs to a specific tracked school
    # (e.g. a school's own theatre program, tagged by category on a shared
    # ticketing page - see sources/ludus.py). The pipeline uses this to also
    # publish the event as a public SchoolContentItem on that school's page
    # (school_sync.py), in addition to the normal local_events row - a
    # school's own show is genuinely both a community event and school
    # content, not one or the other.
    school_slug: str | None = None


class Source(ABC):
    """Adapter interface. Each source produces a list of RawEvent."""

    name: str
    # Parts of a multi-feed source (e.g. one Google Calendar of several) that
    # failed while the rest fetched fine - set by fetch(), surfaced by the
    # pipeline as a partial failure so the run still goes WARNING.
    partial_failures: list[str] = []
    # Set by fetch() only when it knows it got every event the site lists from
    # now until this moment: a dated API query that paged to its own end. The
    # pipeline then removes this source's stored events starting before it
    # that the site no longer lists (a cancelled or withdrawn event otherwise
    # stayed on /local and in the chatbot until its date passed). Leave it None
    # when the list can be partial - an RSS feed's latest items, a search, a
    # page cap reached - since nothing could then be safely removed.
    listed_until: datetime | None = None

    @abstractmethod
    async def fetch(self) -> list[RawEvent]:  # pragma: no cover — abstract
        ...
