"""Fetches and parses a district's own events calendar (.ics feed) -
holidays, early dismissals, in-service days, and other office/school
closures. Confirmed real (Cherry Hill Public Schools): the calendar page
itself never renders a plain link to this feed - the "Subscribe to
calendar" button's URL is only ever handed to `navigator.clipboard.
writeText()` by the page's own JS, not present anywhere in the DOM/HTML.
Found by scripting a real browser click and intercepting that clipboard
write (see git history / notes for the discovery script) rather than
reverse-engineering the endpoint by guessing paths.

Ported from billz's `backend/events/sources/ical.py` (its generic local-
events ICS adapter) - same timezone-anchoring fix, same approach, applied
here to one specific district feed instead of many general-purpose ones.
"""

import hashlib
import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup
from dateutil.rrule import rrulestr
from icalendar import Calendar
from icalendar.prop import vRecur

from services import incidentiq, rotation_day
from services.html_attr import attr

logger = logging.getLogger(__name__)

_ET = ZoneInfo("America/New_York")
# Which occurrences of a recurring event are stored: the same span the
# Apptegy feeds are read over (scheduler/jobs/district_calendar_scan.py).
_RECUR_PAST = timedelta(days=120)
_RECUR_FUTURE = timedelta(days=400)
_MAX_OCCURRENCES = 400


def _as_datetime(value) -> tuple[datetime | None, bool]:
    """Coerce an iCal DATE/DATETIME into a tz-aware datetime, returning
    (value, is_all_day).

    A bare iCal DATE (all-day event - "DISTRICT CLOSED", "FIRST DAY OF
    SCHOOL") has no timezone of its own - it's a floating calendar date.
    Anchoring it to UTC midnight is wrong: converted back to America/
    New_York for display, that lands on the *previous* local day. Anchor
    to ET midnight instead - the same off-by-one class of bug already
    fixed once in this codebase for Smore/lunch-menu dates
    (content_extractor.py:_parse_date)."""
    if value is None:
        return None, False
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=_ET)), False
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=_ET), True
    return None, False


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _moment(value) -> datetime:
    """_as_datetime's value, raising on anything that isn't a date: a caller
    skips the event rather than store it with no time."""
    moment, _ = _as_datetime(value)
    if moment is None:
        raise ValueError(f"not an iCal date: {value!r}")
    return moment


def _instant(value) -> datetime:
    """For matching an occurrence to a RECURRENCE-ID or EXDATE however each
    spells its time (a TZID, UTC, or a bare date)."""
    return _moment(value).astimezone(UTC)


def _occurrences(component, start_value) -> list:
    """The starts (date or datetime, like DTSTART) of a recurring VEVENT in
    the stored window: RRULE plus RDATE, minus EXDATE. Read as its master
    alone, a feed's "Early Dismissal - every Wednesday" showed on the first
    Wednesday only. UNTIL is applied here rather than by dateutil, which
    refuses one whose timezone-awareness differs from DTSTART's - and feeds
    write a UTC UNTIL for an all-day series."""
    all_day = not isinstance(start_value, datetime)
    anchor = datetime.combine(start_value, time.min) if all_day else start_value

    def like_anchor(value) -> datetime:
        if not isinstance(value, datetime):
            value = datetime.combine(value, time.min)
        if anchor.tzinfo is None:
            return value.astimezone(_ET).replace(tzinfo=None) if value.tzinfo else value
        return value if value.tzinfo else value.replace(tzinfo=_ET)

    now = like_anchor(datetime.now(_ET))
    first, last = now - _RECUR_PAST, now + _RECUR_FUTURE

    found: list[datetime] = []
    for recur in _as_list(component.get("RRULE")):
        parts = dict(recur)
        until = (parts.pop("UNTIL", None) or [None])[0]
        if until is not None and not isinstance(until, datetime):
            until = datetime.combine(until, time.max)  # an UNTIL date includes that whole day
        stop = like_anchor(until) if until is not None else None
        rule = rrulestr(vRecur(parts).to_ical().decode(), dtstart=anchor)
        for occ in rule.xafter(first, count=_MAX_OCCURRENCES, inc=True):
            if occ > last or (stop is not None and occ > stop):
                break
            found.append(occ)
    for rdate in _as_list(component.get("RDATE")):
        for d in rdate.dts:
            value = d.dt[0] if isinstance(d.dt, tuple) else d.dt  # a PERIOD starts the occurrence
            occ = like_anchor(value)
            if first <= occ <= last:
                found.append(occ)
    excluded = {_instant(d.dt) for exdate in _as_list(component.get("EXDATE")) for d in exdate.dts}
    out, seen = [], set()
    for occ in sorted(found):
        value = occ.date() if all_day else occ
        key = _instant(value)
        if key in excluded or key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def _cancelled(component) -> bool:
    return str(component.get("STATUS") or "").upper() == "CANCELLED"


_CYCLE_DAY_RE = re.compile(r"^\s*Cycle\s+(Day\s+\d+)\s*$", re.I)


def _stable_uid(uid: str | None, title: str, dt: datetime) -> str:
    if uid:
        return uid
    digest = hashlib.sha1(f"{title}|{dt.isoformat()}".encode()).hexdigest()
    return f"hash:{digest[:24]}"


_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_BLOCK_TAGS = ("p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "tr")


def description_text(raw: str | None) -> str | None:
    """Plain text for a VEVENT DESCRIPTION.

    Google Calendar stores a description edited in its rich-text box as
    HTML and exports it verbatim - confirmed on Cherry Hill East's school
    calendar, where "PSAT DAY" arrived as `...all<i> </i><b><i>10</i></b>
    <b><i>th </i></b>...` and the tags showed up literally on the page.
    Plain-text descriptions pass through untouched (only trimmed). Line
    breaks are kept - the frontend renders descriptions with pre-line.
    """
    text = (raw or "").strip()
    if not text:
        return None
    if not _TAG_RE.search(text):
        return text
    soup = BeautifulSoup(text, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for a in soup.find_all("a", href=True):
        # Keep the destination when the link text doesn't already show it,
        # since the text alone ("Sign up here") is useless without the href.
        label = a.get_text().strip()
        href = attr(a, "href").strip()
        if href and href not in label and not href.startswith("mailto:"):
            a.replace_with(f"{label} ({href})" if label else href)
    for el in soup.find_all(_BLOCK_TAGS):
        el.insert_before("\n")
        el.insert_after("\n")
    lines = [" ".join(line.replace("\xa0", " ").split()) for line in soup.get_text().split("\n")]
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return cleaned or None


async def fetch_district_calendar(ics_url: str, timeout: float = 30.0, since: datetime | None = None) -> list[dict]:
    """Returns a list of {external_uid, title, description, start_date,
    end_date, is_all_day} dicts, one per VEVENT. An Incident IQ feed key
    (Pine Hill's facilities calendars) is routed to its own adapter.
    `since` drops events over before it: Mantua's Google calendars go back to
    2010 (5,944 events)."""
    if incidentiq.is_incidentiq_feed(ics_url):
        return await incidentiq.fetch_events(ics_url, timeout)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        resp = await client.get(ics_url, headers={"User-Agent": "schoolz-district-calendar/1.0"})
        resp.raise_for_status()
        body = resp.content

    try:
        cal = Calendar.from_ical(body)  # pyright: ignore[reportArgumentType] - it decodes bytes itself; the stub says str
    except Exception as exc:  # noqa: BLE001
        logger.warning("district_calendar_parse_failed", extra={"url": ics_url, "error": str(exc)})
        return []

    # Occurrences a series' own override VEVENT replaces (moved, edited or
    # cancelled): the override stands in for them.
    overridden: set[tuple[str, datetime]] = set()
    for component in cal.walk("VEVENT"):
        recurrence_id = component.get("RECURRENCE-ID")
        if component.get("UID") and recurrence_id is not None:
            # An unreadable RECURRENCE-ID replaces nothing; the series stands.
            try:
                overridden.add((str(component.get("UID")), _instant(recurrence_id.dt)))
            except Exception:  # noqa: BLE001, S110
                pass

    regenerated_uids = "/sndreq/generateCalendarICS.php" in ics_url
    out: list[dict] = []
    for component in cal.walk("VEVENT"):
        try:
            if _cancelled(component):
                continue
            dtstart = component.get("DTSTART")
            if dtstart is None:
                continue
            start, is_all_day = _as_datetime(dtstart.dt)
            if start is None:
                continue
            dtend = component.get("DTEND")
            end, _ = _as_datetime(dtend.dt) if dtend is not None else (None, False)

            title = str(component.get("SUMMARY") or "").strip() or "(untitled)"
            # Chesterfield's specials rotation is "Cycle Day 3": the same
            # marker every rotation reader expects as "Day 3".
            title = _CYCLE_DAY_RE.sub(r"\1", title)
            # Mantua writes its lettered days "DAY A", Swedesboro-Woolwich
            # "A Day" and "Day A": one spelling for every reader.
            title = rotation_day.canonical_title(title)
            description = description_text(str(component.get("DESCRIPTION") or ""))
            # Smart Sites' generated feed mints every UID afresh each time it
            # rebuilds the file (Palmyra: PHP uniqid, every few hours), which
            # would retire and re-add every row; key those on title and start.
            uid = str(component.get("UID")) if component.get("UID") and not regenerated_uids else None
            # A moved/edited instance of a recurring series is its own VEVENT
            # carrying the series' UID plus a RECURRENCE-ID. Keyed on the UID
            # alone it collides with the master (Woodbury's board meeting
            # showed twice), so the instance is keyed by the occurrence it
            # replaces.
            recurrence_id = component.get("RECURRENCE-ID")
            if uid and recurrence_id is not None:
                uid = f"{uid}#{_moment(recurrence_id.dt).isoformat()}"

            starts = [dtstart.dt]
            if recurrence_id is None and component.get("RRULE") is not None:
                starts = _occurrences(component, dtstart.dt)
            for value in starts:
                occ_start = _moment(value)
                occ_end = end + (occ_start - start) if end is not None else None
                if since and _instant(occ_end or occ_start) < since:
                    continue
                if uid and recurrence_id is None and (uid, _instant(value)) in overridden:
                    continue
                # The first occurrence keeps the series' UID, so a row stored
                # before recurrences were read stays the same row; the rest
                # are keyed like an override of that occurrence would be.
                occ_uid = uid if occ_start == start or not uid else f"{uid}#{occ_start.isoformat()}"
                out.append(
                    {
                        "external_uid": _stable_uid(occ_uid, title, occ_start),
                        "title": title[:300],
                        "description": description,
                        "start_date": occ_start,
                        "end_date": occ_end,
                        "is_all_day": is_all_day,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("district_calendar_vevent_skipped", extra={"url": ics_url, "error": str(exc)})
            continue
    return out


_GRADE_SPAN_RE = re.compile(
    r"(?:\(|\bgrades?\s+|(?=\b(?:kindergarten|pre-?k|pk|k)\s*[-–]))\s*(pre-?k|pk|preschool|kindergarten|k|\d{1,2})\s*[-–]\s*(?:grades?\s*)?(\d{1,2})\b",
    re.I,
)
# (lowest grade, highest grade, school type); preschool is grade -1.
_TYPE_GRADES = [(-1, -1, "other"), (0, 5, "elementary"), (6, 8, "middle"), (9, 12, "high"), (9, 12, "alternative")]


def school_types_from_title(title: str, schools: list[tuple[str, str | None, str | None]] | None = None) -> list[str] | None:
    """School types a district-wide feed event is really scoped to, when its
    title names a grade span - confirmed real: "STUDENT EARLY DISMISSAL
    (PRESCHOOL-8): Pre-K, Elementary, and Middle Conferences" sits on the
    main district feed with no type filter, so both high schools showed an
    early dismissal all conference week. Only a parenthesised span, one after
    "Grade(s)" or one starting at kindergarten or pre-K (Ewing: "Kindergarten -
    Grade 8"; East Windsor: "Early Dismissal, Pre-K-5 Parent Teacher Conferences")
    counts, so a stray number pair can't narrow a closure."""
    m = _GRADE_SPAN_RE.search(title or "")
    if not m:
        return _types_named_only(title or "", schools)
    lo_raw, hi = m.group(1).lower(), int(m.group(2))
    lo = -1 if lo_raw.startswith("p") else 0 if lo_raw in ("k", "kindergarten") else int(lo_raw)
    if hi < lo or hi > 12:
        return None
    types = [t for g_lo, g_hi, t in _TYPE_GRADES if g_lo <= hi and lo <= g_hi]
    return types or None


# "Early Dismissal- Jr. Sr. High Only", "Early Dismissal - Conferences- PES and
# Memorial Only" (Pitman): a title that says "only" is for the schools it names,
# by type word or by one of the district's own schools (its short name, its
# name, or the initials Pitman writes, "PES"). A school's initials narrow without
# the "only" (Robbinsville: "Early Dismissal SES & PRMS", "RHS Final Exams -
# Early Dismissal"): capitals that spell one of its schools aren't an accident.
_ONLY_RE = re.compile(r"\bonly\b", re.I)
_ALL_STUDENTS_RE = re.compile(r"\ball\s+students\b", re.I)
_ONLY_TYPE_WORDS = [
    (re.compile(r"\bjr\.?\s*/?\s*sr\.?\s*(?:high|hs)\b|\bhigh\s+schools?\b|\bhs\b", re.I), "high"),
    (re.compile(r"\bmiddle\s+schools?\b|\bms\b", re.I), "middle"),
    # Woodbridge abbreviates: "1-4 Early Dismissal - Elem ONLY".
    (re.compile(r"\belementar(?:y|ies)\b|\belem\b", re.I), "elementary"),
]


# Audubon writes "Early Dismissal for APS, HAS, MAS ONLY": Haviland Avenue
# Elementary School without its level word, Audubon Preschool as "Pre School".
_LEVEL_WORD_RE = re.compile(r"^(?:elementary|primary|intermediate|middle|high|jr|sr|junior|senior)$", re.I)


def _school_tells(name: str, short_name: str | None) -> tuple[list[str], str | None, str | None]:
    """(names matched case-insensitively, initials matched exactly, the
    initials a district shortens them to - no level word - or None)."""
    words = [w for w in re.split(r"[\s/.]+", name) if w]
    names = [n for n in (short_name, re.sub(r"\s+school$", "", name, flags=re.I), name) if n and len(n) >= 4]
    initials = "".join(w[0] for w in words if w[0].isupper())
    loose_words = [part for w in words if not _LEVEL_WORD_RE.match(w) for part in (("Pre", "School") if w.lower() == "preschool" else (w,))]
    loose = "".join(w[0] for w in loose_words if w[0].isupper())
    return names, initials if len(initials) >= 3 else None, loose if len(loose) >= 3 and loose != initials else None


# Carteret's calendar labels a row with a closing parenthetical instead of
# "only": "Early Dismissal - Parent/Teacher Meetings (High School)", "Back to
# School Night (Nathan Hale)". It narrows only when everything inside names a
# kind of school or one of the district's own, so "(Thanksgiving)" never does.
_TRAILING_PAREN_RE = re.compile(r"\(([^()]+)\)\s*$")
_PAREN_SPLIT_RE = re.compile(r"\s*(?:,|&|/|\band\b)\s*", re.I)
_PAREN_TYPE_WORDS = {
    "elementary": "elementary", "elementaries": "elementary", "middle": "middle",
    "high": "high", "junior high": "middle", "jr high": "middle", "jr. high": "middle",
}


def _types_in_parenthetical(title: str, schools: list[tuple[str, str | None, str | None]] | None) -> set[str]:
    m = _TRAILING_PAREN_RE.search(title)
    if not m:
        return set()
    types: set[str] = set()
    for part in (p for p in _PAREN_SPLIT_RE.split(m.group(1)) if p.strip()):
        label = re.sub(r"\s+schools?$", "", part.strip(), flags=re.I).lower()
        if label in _PAREN_TYPE_WORDS:
            types.add(_PAREN_TYPE_WORDS[label])
            continue
        hit = None
        for name, short_name, school_type in schools or []:
            names, initials, _loose = _school_tells(name, short_name)
            if school_type and (part.strip().lower() in {n.lower() for n in names} or part.strip() == initials):
                hit = school_type
                break
        if hit is None:
            return set()
        types.add(hit)
    return types


def _types_named_only(title: str, schools: list[tuple[str, str | None, str | None]] | None) -> list[str] | None:
    # Hamilton's "One-Session Day - All Students / HS Only Exam #2": everyone's.
    if _ALL_STUDENTS_RE.search(title):
        return None
    says_only = bool(_ONLY_RE.search(title))
    types = {t for rx, t in _ONLY_TYPE_WORDS if rx.search(title)} if says_only else set()
    types |= _types_in_parenthetical(title, schools)
    loose_types: list[str] = []
    for name, short_name, school_type in schools or []:
        names, initials, loose = _school_tells(name, short_name)
        named = says_only and any(re.search(rf"\b{re.escape(n)}\b", title, re.I) for n in names)
        if school_type and (named or (initials and re.search(rf"\b{initials}\b", title))):
            types.add(school_type)
        if school_type and loose and re.search(rf"\b{loose}\b", title):
            loose_types.append(school_type)
    # Shortened initials are three ordinary capitals ("HAS"), so they count
    # only beside an "only" or a second school's.
    if says_only or len(loose_types) >= 2:
        types.update(loose_types)
    # Naming every kind of school the district has narrows nothing.
    if not types or (schools and types >= {t for _, _, t in schools if t}):
        return None
    return sorted(types)
