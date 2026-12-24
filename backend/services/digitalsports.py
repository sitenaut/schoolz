"""DigitalSports (`<school>.digitalsports.com`, "Powered by VantageSportz") - the
athletics-scheduling platform behind `School.athletics_url` when that link is a
`<host>.digitalsports.com` site (Wood-Ridge; the North Jersey Interscholastic
Conference's schools). No auth, server-rendered, plain httpx.

Their robots.txt allows the schedule pages and asks for 10 seconds between
requests (`Crawl-delay: 10`). We once ignored it - about 3,600 requests a day,
back to back - and on 2026-12-22 every one of their sites began answering 403.
So all requests to the vendor go through `_get`: one at a time, CRAWL_DELAY_S
apart, whichever school they are for. A refusal stops everything for
REFUSED_FOR_S and is kept in the database (app_settings, REFUSAL_KEY): held in
memory, every deploy forgot it and asked them again. Never send these through
the scraper or a browser's user agent to get past a refusal.

The schedule page (`/pages/schedule/schedule.php`) pages by week: its arrows
call

    GET /pages/schedule/call-school-ajax.php?filter=bydate&date=YYYY-MM-DD

which returns that date and the six days after it as one `<h2>` per day and a
`.schedule-table` of rows. That HTML is what the site shows, so it is the source
here, not the FullCalendar feed (`schedule-json.php`, a POST that takes Unix
`start`/`end`): the feed still lists the originals of rescheduled games, and
omits some games the page shows.

Row shape:
    <td><strong>4:00 PM</strong></td>
    <td><a href='javascript:showEventDetailsNew(7483894);'>Soccer: Boys Junior Varsity Game</a>
        <span class="add-event-info">(Rescheduled from 10-28-26)</span></td>
    <td><span class="opponent">vs X High School</span> @ <a>Venue</a></td>
An away game has no `.opponent` class: `<span class='theme-color'> @ X</span> @ <a>Venue</a>`.
"""

import asyncio
import logging
import re
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.dialects.postgresql import insert

import database
from models import AppSetting
from scheduler.errors import ScanError

logger = logging.getLogger(__name__)

SOURCE = "digitalsports"

# Names us and says how to reach us. Not a way past a refusal: the name in front
# is the one they refused, so a rule against it still matches.
USER_AGENT = "schoolz-athletics/1.0 (+https://schoolz.sitenaut.com/contact)"
CRAWL_DELAY_S = 10.0
REFUSED_FOR_S = 24 * 3600
# The app_settings row that exists while they are refusing us:
# {"refused_at": ISO time, "host": ..., "status": ...}.
REFUSAL_KEY = "digitalsports_refusal"
_REFUSALS = frozenset({401, 403, 429})
# Under a day, so a daily scan always reads afresh, and long enough that a
# middle school listed on its high school's site reuses that site's pages.
_WEEK_TTL_S = 20 * 3600
# A site that is down gets this many tries in a row, not one per week.
_GIVE_UP_AFTER = 3

_ET = ZoneInfo("America/New_York")
_HOST_RE = re.compile(r"^https?://([a-z0-9-]+)\.digitalsports\.com(?:[/?#]|$)", re.I)
_PATH = "/pages/schedule/call-school-ajax.php"
_EVENT_ID_RE = re.compile(r"showEventDetailsNew\((\d+)\)")
_DAY_RE = re.compile(r"([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)\s+(\d{4})")
# "Soccer: Boys Junior Varsity Game" -> sport, team, what it is.
_TITLE_RE = re.compile(r"^(?P<sport>[^:]+):\s*(?P<team>.+?)\s+(?P<kind>Game|Scrimmage|Practice|Tournament|Match|Meet)$", re.I)


def host_from_athletics_url(athletics_url: str | None) -> str | None:
    """The `<school>.digitalsports.com` subdomain, or None for any other link.
    Only a school's own site has a schedule to read; the bare digitalsports.com
    is the vendor's."""
    m = _HOST_RE.match((athletics_url or "").strip())
    if not m or m.group(1).lower() in ("www", "leagueminder"):
        return None
    return m.group(1).lower()


def _week_starts(start: date, end: date) -> list[date]:
    """Mondays covering [start, end]. The endpoint returns the given date plus
    six days, so stepping by 7 from a Monday tiles the range with no overlap."""
    day = start - timedelta(days=start.weekday())
    out = []
    while day <= end:
        out.append(day)
        day += timedelta(days=7)
    return out


def _parse_day(text: str) -> date | None:
    m = _DAY_RE.search(text)
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y").date()
    except ValueError:
        return None


def _start(day: date, time_text: str) -> tuple[datetime, bool]:
    try:
        t = datetime.strptime(time_text.strip().upper(), "%I:%M %p").time()
    except ValueError:
        return datetime(day.year, day.month, day.day, tzinfo=_ET), True
    return datetime.combine(day, t, tzinfo=_ET), False


def parse_week(html: str) -> list[dict]:
    """Events of one weekly page, in the same shape as services.arbiter.fetch_events
    ({external_uid, kind, team, title, description, start_date, end_date,
    is_all_day}). `kind` is "game" for everything with a team, "event" for a
    school event with none. Practices are dropped: they are the team's
    business, and dozens a week."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[dict] = []
    for heading in soup.find_all("h2"):
        day = _parse_day(heading.get_text(" ", strip=True))
        table = heading.find_next_sibling("table")
        if not day or not table:
            continue
        for row in table.select("tbody tr"):
            cells = row.find_all("td")
            link = row.find("a", href=_EVENT_ID_RE)
            event = _EVENT_ID_RE.search(str(link["href"])) if link else None
            if len(cells) < 3 or not link or not event:
                continue
            event_id = event.group(1)
            name = " ".join(link.get_text(" ", strip=True).split())
            m = _TITLE_RE.match(name)
            kind_word = m.group("kind").title() if m else None
            if kind_word == "Practice":
                continue
            notes = [" ".join(s.get_text(" ", strip=True).split()) for s in cells[1].select(".add-event-info")]
            # An "away" opponent is a bare theme-color span; a home one is .opponent.
            details = cells[2]
            opp_span = details.select_one("span.opponent") or details.find("span", class_="theme-color")
            opponent = " ".join(opp_span.get_text(" ", strip=True).split()) if opp_span else ""
            venue_link = details.find("a", onclick=re.compile(r"details\.php"))
            venue = " ".join(venue_link.get_text(" ", strip=True).split()) if venue_link else ""
            if venue.upper() in ("TBD", "TBA"):
                venue = ""
            # A school event has no team: its name is the cell's text ahead of the venue.
            if venue_link:
                venue_link.extract()
            cell_text = " ".join(details.get_text(" ", strip=True).split()).rstrip("@ ").strip()
            start_dt, is_all_day = _start(day, cells[0].get_text(" ", strip=True))

            if m:
                team = f"{m.group('sport').strip()} - {m.group('team').strip()}"
                title = f"{team} {opponent}".strip()
                if kind_word != "Game":
                    title += f" ({kind_word})"
                kind = "game"
            else:
                team, title, kind = "", cell_text or name.strip() or "(untitled)", "event"
            # Notes like "Game" or "Season" only repeat the title; keep the
            # informative ones ("Rescheduled from", "Senior Night", a tournament).
            keep = [n for n in notes if n.lower() not in ("game", "season", "season game", "season games", "match")]
            description = " - ".join(part for part in ([venue] + keep) if part) or None
            out.append(
                {
                    "external_uid": f"ds:{event_id}",
                    "kind": kind,
                    "team": team,
                    "title": title,
                    "description": description,
                    "start_date": start_dt,
                    "end_date": None,
                    "is_all_day": is_all_day,
                }
            )
    return out


class Refused(Exception):
    """The vendor is refusing us. Not a scan failure to retry: we stay away."""


class _Vendor:
    """What this process knows about the vendor: when it was last asked, and the
    weeks already read. Whether they are refusing us is not here: a restart must
    not forget that (_refused_at)."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.asked_at: float | None = None
        self.weeks: dict[tuple[str, date], tuple[float, list[dict]]] = {}


_vendor = _Vendor()


async def _refused_at() -> datetime | None:
    async with database.SessionLocal() as db:
        row = await db.get(AppSetting, REFUSAL_KEY)
        return datetime.fromisoformat(row.value["refused_at"]) if row else None


async def _save_refusal(host: str, status: int) -> None:
    """In a session of its own, committed at once: a deploy that cuts the scan
    off must not lose it."""
    now = datetime.now(UTC)
    value = {"refused_at": now.isoformat(), "host": host, "status": status}
    async with database.SessionLocal() as db:
        row = insert(AppSetting).values(key=REFUSAL_KEY, value=value, updated_at=now)
        await db.execute(row.on_conflict_do_update(index_elements=[AppSetting.key], set_={"value": value, "updated_at": now}))
        await db.commit()


async def _clear_refusal() -> None:
    async with database.SessionLocal() as db:
        row = await db.get(AppSetting, REFUSAL_KEY)
        if row:
            await db.delete(row)
            await db.commit()


async def _get(client: httpx.AsyncClient, host: str, monday: date) -> httpx.Response:
    """One request, in turn and CRAWL_DELAY_S after the last one finished."""
    async with _vendor.lock:
        # Checked inside the lock: another school's scan may have been refused
        # while this one waited its turn.
        refused_at = await _refused_at()
        if refused_at is not None and datetime.now(UTC) - refused_at < timedelta(seconds=REFUSED_FOR_S):
            raise Refused("digitalsports.com refused us in the last day, so it wasn't asked again")
        if _vendor.asked_at is not None:
            await asyncio.sleep(max(0.0, _vendor.asked_at + CRAWL_DELAY_S - time.monotonic()))
        try:
            resp = await client.get(f"https://{host}.digitalsports.com{_PATH}", params={"filter": "bydate", "date": monday.isoformat()})
        finally:
            _vendor.asked_at = time.monotonic()
        if resp.status_code in _REFUSALS:
            await _save_refusal(host, resp.status_code)
            raise Refused(f"{host}.digitalsports.com answered HTTP {resp.status_code}")
        # Only a page they served ends it: a 5xx says nothing about whether
        # they'd have us back.
        if refused_at is not None and resp.is_success:
            await _clear_refusal()
        return resp


async def fetch_events(host: str, start: date, end: date, timeout: float = 30.0) -> tuple[list[dict], list[date]]:
    """(events in [start, end], Mondays of the weeks that couldn't be read), one
    request per week. The caller must not take a missing game in an unread week
    for a cancelled one. Raises Refused, or ScanError when no week was read."""
    now = time.monotonic()
    _vendor.weeks = {k: v for k, v in _vendor.weeks.items() if now - v[0] < _WEEK_TTL_S}
    out: dict[str, dict] = {}
    unread: list[date] = []
    failed_in_a_row = 0
    weeks = _week_starts(start, end)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        for monday in weeks:
            stored = _vendor.weeks.get((host, monday))
            if stored is None:
                if failed_in_a_row >= _GIVE_UP_AFTER:
                    unread.append(monday)
                    continue
                try:
                    resp = await _get(client, host, monday)
                    resp.raise_for_status()
                except httpx.HTTPError as exc:
                    logger.warning("digitalsports_week_unread", extra={"host": host, "week": monday.isoformat(), "reason": f"{type(exc).__name__}: {exc}"[:200]})
                    failed_in_a_row += 1
                    unread.append(monday)
                    continue
                failed_in_a_row = 0
                stored = _vendor.weeks[(host, monday)] = (time.monotonic(), parse_week(resp.text))
            for event in stored[1]:
                if start <= event["start_date"].date() <= end:
                    # A copy: the scan adds its own fields, and a sibling
                    # school's scan reads the same stored week.
                    out[event["external_uid"]] = dict(event)
    if weeks and len(unread) == len(weeks):
        raise ScanError("source_unavailable", f"{host}.digitalsports.com: no weekly schedule page could be read", stage="fetch")
    return list(out.values()), unread
