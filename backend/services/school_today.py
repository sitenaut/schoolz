"""Assembles one "Today" card for a school - the parent-facing home feed.

Everything here is derived from data the scans already produce; nothing
is fetched live. Day status comes from the district ICS feed items
(`SCHOOLS CLOSED - ...`, `EARLY DISMISSAL`, `DISTRICT CLOSED`) plus any
newsletter-extracted closure, the rotation label from the elementary
"Day N" feed, lunch from whichever LunchMenu applies, and contacts from
StaffMember.role (services/staff_roles.py).
"""

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    DistrictTransportation,
    GuardianStudentLink,
    LunchMenu,
    LunchMenuItem,
    SaccProgram,
    School,
    SchoolContentItem,
    StaffMember,
    Student,
)
from schemas import (
    CurrentPeriodOut,
    DayBlockOut,
    NextRotationOut,
    SchoolContentItemOut,
    SchoolOut,
    SchoolTodayOut,
    TodayContactOut,
    TodayCurrentClassOut,
    TodayDayOffOut,
    TodayDayOut,
    TodayKidSpecialOut,
    TodayLunchOut,
    TodaySaccOut,
    TodayTransportationOut,
    TodayWeatherOut,
)
from services import i18n_strings, rotation_day
from services import specials as specials_svc
from services.arbiter import ATHLETICS_SOURCES
from services.bell_schedule import current_period as _compute_current_period
from services.bell_schedule import is_long_block_day, lettered_day
from services.content_translation import Localized, apply_translations, localize_out
from services.hs_rotation import blocks_from_description
from services.school_status import is_break_only, says_closed
from services.staff_roles import CONTACT_ROLES
from services.transportation import late_bus_for_school
from services.weather import pick_weather_day, today_weather

LOCAL_TZ = ZoneInfo("America/New_York")

# Its own patterns rather than services/school_status.py's is_status_title,
# which also counts bare "in-service"/"conference" - those would wrongly
# outrank early_dismissal's precedence here on a real title like "EARLY
# DISMISSAL - Staff In-Service" (test_school_today.py:
# test_classify_day_precedence_and_labels pins this). Closed is the shared
# school_status.says_closed: a bare "closed" counts, as most feeds word a
# closure, an office's or a gym's doesn't. "No Students" (a staff
# development day) and "Single Session" (a half day) are how Delran and
# Cinnaminson word it, "4 Hour Day for Students" Edgewater Park, "Reduced
# Day" Trenton.
_EARLY_RE = re.compile(r"\bearly\s+dismiss(?:al?|l)?\b|\bhalf[\s-]days?\b|\breduced\s+days?\b|\babbreviated\s+(?:days?|sessions?|schedules?)\b|\b(?:singles?|one)[\s-]session\b|\b\d\s*-?\s*hour\s+(?:day|session)\b|(?:\b1/2|½)\s*-?\s*day\b|(?:^|[^\d:])(?:1[0-2]|1|2(?!:[1-5]\d))(?::[0-5]\d)?\s*(?:[ap]\.?m\.?)?\s*(?:student\s+)?dismissal\b(?!.*\bpre-?schools?\b)", re.I)
# A status title scoped to grades by its own wording: "PCPEP - K-8 Single
# Session", "K-5 Single Session - Parent Conferences".
_PRESCHOOL_ONLY_RE = re.compile(r"\bpre-?(?:school|k)\b.*\bonly\b|\bonly\b.*\bpre-?(?:school|k)\b", re.I)
_GRADES_THROUGH_RE = re.compile(r"\b(?:Pre-?K|PK|K)\s*-\s*(\d{1,2})\b", re.I)
_DELAY_RE = re.compile(r"\bdelayed\s+opening\b|\b\d\s*-?\s*hour\s+delay\b", re.I)
_UPCOMING_CATEGORIES = ("event", "deadline", "initiative", "reminder", "marking_period")
_UPCOMING_WINDOW_DAYS = 60
_ALERT_WINDOW_DAYS = 7
# How far back a closure may have started and still be running: one row
# covers a whole winter recess. Longer than any break; only status items
# reach back (see build_today), so months-long fundraisers stay out.
_ONGOING_STATUS_LOOKBACK_DAYS = 31

_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def starts_or_runs_from(start_at: datetime):
    """Items that start at `start_at` or later, or began up to
    _ONGOING_STATUS_LOOKBACK_DAYS earlier and are still going: a recess
    stored as one row from Dec 24 still closes Dec 29. Overlap as GET
    /calendar has it (an all-day end_date is the exclusive day after). The
    caller keeps only status items among the ones that began earlier."""
    return or_(
        SchoolContentItem.start_date >= start_at,
        and_(
            SchoolContentItem.start_date >= start_at - timedelta(days=_ONGOING_STATUS_LOOKBACK_DAYS),
            or_(
                and_(SchoolContentItem.is_all_day.is_(True), SchoolContentItem.end_date > start_at),
                and_(SchoolContentItem.is_all_day.is_(False), SchoolContentItem.end_date >= start_at),
            ),
        ),
    )


def local_date(dt: datetime) -> date:
    if dt.tzinfo is None:
        return dt.date()
    return dt.astimezone(LOCAL_TZ).date()


def _closure_reason(title: str) -> str | None:
    # "District Closed for Students - FALL RECESS" is labelled "FALL RECESS",
    # Mantua's "DIST: Schools Closed - Storm Damage" "Storm Damage",
    # East Windsor's "Schools Closed, Labor Day" "Labor Day".
    return re.sub(
        r"^\s*(?:[\w'./]+:\s*)?(schools?|district)(?:\s+(?:is|are))?\s+closed(?:\s+(?:for|to)\s+(?:all\s+)?students(?:\s+only)?)?\s*[-:–,]?\s*",
        "",
        title,
        flags=re.I,
    ).strip() or None


def classify_day(titles: list[str]) -> tuple[str, str | None]:
    """Returns (status, label) from the titles of every item landing on a
    day. Closed beats early dismissal beats delay beats open, except that a
    closure known only from a break's name ("Winter Recess") loses to an
    early dismissal that day. The label is the closure's own reason ("Labor
    Day") with the boilerplate prefix stripped, since the status already
    says "closed". A closure that gives a reason labels the day over a bare
    "SCHOOL CLOSED" beside it, whichever row came back first: High School
    East's strip read "Closed" on Nov 5 and "NJEA Convention" on Nov 6."""
    closures = [t for t in titles if says_closed(t) and not is_break_only(t)]
    if closures:
        return "closed", next(filter(None, map(_closure_reason, closures)), None)
    for t in titles:
        if _EARLY_RE.search(t):
            return "early_dismissal", "Early dismissal"
    for t in titles:
        if is_break_only(t):
            return "closed", t.strip()
    for t in titles:
        if _DELAY_RE.search(t):
            return "delayed", t
    return "open", None


def _item_date_range(item: SchoolContentItem) -> list[date]:
    """Every calendar day an item covers, not just its start_date - a
    multi-day item (real case: "SCHOOLS CLOSED - NJEA Convention" spanning
    Nov 5-6) was otherwise only ever classified as closed on its first day,
    with the second day silently showing "Open" (both here and on the
    frontend calendar grid, which had the identical bug independently).
    All-day multi-day events store end_date as the ICS convention's
    exclusive day-after-the-last-day (confirmed real: Nov 5 start, Nov 7
    end, covering Nov 5-6) - a timed item's end_date, if it spans a later
    calendar day at all, is treated as inclusive of that day instead."""
    if item.start_date is None:
        return []
    start_d = local_date(item.start_date)
    if not item.end_date:
        return [start_d]
    end_d = local_date(item.end_date)
    if item.is_all_day:
        end_d -= timedelta(days=1)
    if end_d <= start_d:
        return [start_d]
    return [start_d + timedelta(days=n) for n in range((end_d - start_d).days + 1)]


def _is_status_item(item: SchoolContentItem) -> bool:
    return bool(says_closed(item.title) or _EARLY_RE.search(item.title) or _DELAY_RE.search(item.title))


def other_grades_only(title: str, school_type: str | None) -> bool:
    """True when a title names a grade span that stops short of this school:
    Delran High's own feed carries "DHS Prom & K-8 PCPEP Single Session",
    which is a half day for the K-8 schools and a full one for the high
    school. Only the unambiguous cases count - a span ending by 8th grade at a
    high school, by 4th at a middle school."""
    # East Greenwich's "Preschool Only Early Dismissal": not a K-6 school's day.
    if _PRESCHOOL_ONLY_RE.search(title):
        return school_type in ("elementary", "middle", "high")
    m = _GRADES_THROUGH_RE.search(title)
    if not m:
        return False
    through = int(m.group(1))
    return (school_type == "high" and through <= 8) or (school_type == "middle" and through <= 4)


def _is_rotation_item(item: SchoolContentItem) -> bool:
    return rotation_day.is_rotation_title(item.title)


def _applies(item: SchoolContentItem, school: School) -> bool:
    return not item.applies_to_school_types or not school.school_type or school.school_type in item.applies_to_school_types


def week_window(today: date) -> list[date]:
    """Mon-Fri of the current week; on a weekend, the coming week."""
    monday = today - timedelta(days=today.weekday())
    if today.weekday() >= 5:
        monday += timedelta(days=7)
    return [monday + timedelta(days=i) for i in range(5)]


async def resolve_lunch_menu(db: AsyncSession, school: School, meal_type: str = "lunch", on: date | None = None) -> LunchMenu | None:
    """The menu for the day `on` (default today): the school's own menus
    first, then the shared district+school_type PDF menu (see
    routers/schools.py for why). Within each, a menu whose days span `on`
    wins, else the next one to start. Not simply the latest parsed: menus
    are often posted a week or more before their month, and the next
    month's then hid the current one (Chesterbrook showed November all
    through late October). With nothing current or upcoming, the latest
    parsed menu of the first tier that has one."""
    on = on or datetime.now(LOCAL_TZ).date()
    tiers = [LunchMenu.school_id == school.id]
    if school.district_id and school.school_type:
        tiers.append((LunchMenu.district_id == school.district_id) & (LunchMenu.school_type == school.school_type))
    fallback = None
    for tier in tiers:
        rows = (
            await db.execute(
                select(LunchMenu, func.min(LunchMenuItem.menu_date), func.max(LunchMenuItem.menu_date))
                .outerjoin(LunchMenuItem, LunchMenuItem.lunch_menu_id == LunchMenu.id)
                .where(tier, LunchMenu.meal_type == meal_type)
                .group_by(LunchMenu.id)
                .order_by(LunchMenu.parsed_at.desc())
            )
        ).all()
        dated = [(menu, local_date(first), local_date(last)) for menu, first, last in rows if first is not None]
        current = next((menu for menu, first, last in dated if first <= on <= last), None)
        if current:
            return current
        upcoming = sorted((first, i) for i, (_, first, _) in enumerate(dated) if first > on)
        if upcoming:
            return dated[upcoming[0][1]][0]
        if fallback is None and rows:
            fallback = rows[0][0]
    return fallback


async def _my_specials(db: AsyncSession, school: School, user_id: str, rotation, today: date, next_day: date, next_label: str, week: list[date]) -> list[TodayKidSpecialOut]:
    """The viewer's own children at this school (as a guardian, or the
    student themself) who have specials on file, with today's/next/week's."""
    guardian_of = select(GuardianStudentLink.student_id).where(GuardianStudentLink.guardian_user_id == user_id)
    kids = (
        await db.execute(
            select(Student).where(Student.school_id == school.id, or_(Student.id.in_(guardian_of), Student.user_id == user_id)).order_by(Student.first_name)
        )
    ).scalars().all()
    specials = await specials_svc.specials_by_student(db, [k.id for k in kids])
    days = {d: rotation(d) for d in {today, next_day, *week}}
    out = []
    for kid in kids:
        mine = specials.get(kid.id)
        if not mine:
            continue
        out.append(
            TodayKidSpecialOut(
                student_id=kid.id,
                first_name=kid.first_name,
                today=specials_svc.subject_on(mine, days[today]),
                next_label=next_label,
                next=specials_svc.subject_on(mine, days[next_day]),
                by_date=specials_svc.by_date(mine, {d: days[d] for d in week}),
            )
        )
    return out


async def _my_current_classes(db: AsyncSession, school: School, user_id: str, now: datetime | None = None) -> list[TodayCurrentClassOut]:
    """The viewer's own children at this school who are in a class RIGHT
    NOW, per their own Genesis-imported period schedule - the high-school
    analogue of _my_specials' "every linked kid at this school" pattern,
    just for a period schedule instead of an elementary specials rotation.
    That shared pattern is what makes 2 or 3 kids at the same school just
    work: each kid who has something to show gets their own row, in the
    same list, with no per-kid-count branching anywhere in this function.

    Local import to avoid a circular dependency - kids_schedule.py itself
    imports several helpers FROM this module (LOCAL_TZ, classify_day,
    etc), so importing it back at module scope here would deadlock the
    import graph. Same lazy-import pattern already used in
    routers/smore_newsletters.py for the same reason."""
    from services import kids_schedule

    guardian_of = select(GuardianStudentLink.student_id).where(GuardianStudentLink.guardian_user_id == user_id)
    kids = (
        await db.execute(
            select(Student).where(Student.school_id == school.id, or_(Student.id.in_(guardian_of), Student.user_id == user_id)).order_by(Student.first_name)
        )
    ).scalars().all()
    out = []
    for kid in kids:
        current = await kids_schedule.current_class_for_student(db, school, kid.id, now)
        if not current:
            continue
        out.append(TodayCurrentClassOut(student_id=kid.id, first_name=kid.first_name, **current))
    return out


def _clock_label(hhmm: str) -> str:
    hour, minute = (int(x) for x in hhmm.split(":"))
    return f"{(hour - 1) % 12 + 1}:{minute:02d}"


def _hours(school: School, status: str, lang: str = "en") -> str | None:
    if status == "closed":
        return None
    if status == "delayed" and school.delayed_opening_time:
        return f"{school.delayed_opening_time}–{school.end_time}" if school.end_time else i18n_strings.hours_phrase("opens", school.delayed_opening_time, lang)
    if status == "early_dismissal" and school.early_dismissal_time:
        return f"{school.start_time}–{school.early_dismissal_time}" if school.start_time else i18n_strings.hours_phrase("out", school.early_dismissal_time, lang)
    # A short day with no short-day time on file: the regular hours would be
    # wrong ("Early dismissal · 9:00 AM–3:30 PM"), so say the status alone.
    if status in ("early_dismissal", "delayed"):
        return None
    if school.start_time and school.end_time:
        return f"{school.start_time}–{school.end_time}"
    return None


async def build_today(db: AsyncSession, school: School, today: date | None = None, user_id: str | None = None, lang: str = "en") -> SchoolTodayOut:
    today = today or datetime.now(LOCAL_TZ).date()
    week = week_window(today)
    range_start = min(today, week[0])
    range_end = today + timedelta(days=_UPCOMING_WINDOW_DAYS)
    range_start_at = datetime.combine(range_start, datetime.min.time(), LOCAL_TZ)

    scope_filter = SchoolContentItem.school_id == school.id
    if school.district_id:
        scope_filter = or_(scope_filter, SchoolContentItem.district_id == school.district_id)
    rows = (
        await db.execute(
            select(SchoolContentItem)
            .where(
                scope_filter,
                SchoolContentItem.is_current.is_(True),
                # Not yet surfaced anywhere in the UI (see arbiter.py) -
                # dozens of games a week per school would swamp the day
                # cards and "upcoming" slots, which have no volume limit of
                # their own the way the general calendar's toggle does.
                SchoolContentItem.source.not_in(ATHLETICS_SOURCES),
                SchoolContentItem.start_date.is_not(None),
                starts_or_runs_from(range_start_at),
                SchoolContentItem.start_date <= datetime.combine(range_end, datetime.max.time(), LOCAL_TZ),
            )
            .order_by(SchoolContentItem.start_date)
        )
    ).scalars().all()
    # Of the items that began before the window, only closures, delays and
    # early dismissals: a six-week fundraiser that started last month isn't
    # news on this week's card, but a recess still running is.
    items = [i for i in rows if i.start_date is not None and _applies(i, school) and (local_date(i.start_date) >= range_start or _is_status_item(i))]

    by_day: dict[date, list[SchoolContentItem]] = {}
    for i in items:
        for d in _item_date_range(i):
            by_day.setdefault(d, []).append(i)

    def day_status(d: date) -> tuple[str, str | None]:
        if d.weekday() >= 5:
            return "weekend", None
        return classify_day([i.title for i in by_day.get(d, []) if not other_grades_only(i.title, school.school_type)])

    def rotation_item(d: date) -> SchoolContentItem | None:
        return next((i for i in by_day.get(d, []) if _is_rotation_item(i)), None)

    def rotation_key(d: date) -> str | None:
        item = rotation_item(d)
        parsed = rotation_day.parse(item.title) if item else None
        return parsed.key if parsed else None

    def rotation(d: date) -> str | None:
        key = rotation_key(d)
        return i18n_strings.rotation_label(key, lang) if key else None

    def rotation_en(d: date) -> str | None:
        # What specials.rotation_number parses ("Day N", "Day C"); `rotation`
        # is localized for display ("Día N") and never matches it.
        key = rotation_key(d)
        return i18n_strings.rotation_label(key, "en") if key else None

    def rotation_blocks(d: date) -> list[str] | None:
        item = rotation_item(d)
        return blocks_from_description(item.description) if item else None

    def lettered(d: date) -> tuple[str, list[dict]] | None:
        return lettered_day(school.bell_periods, day_status(d)[0], rotation_blocks(d))

    def is_long_block(d: date) -> bool:
        return is_long_block_day(school.bell_periods, rotation_blocks(d))

    status, _ = day_status(today)
    next_day = today + timedelta(days=1)
    while next_day.weekday() >= 5 or day_status(next_day)[0] == "closed":
        next_day += timedelta(days=1)
        if next_day > today + timedelta(days=14):
            break

    # Lunch: today's + the next school day's, each from the menu covering
    # that day (the next school day can be in next month's menu).
    menu = await resolve_lunch_menu(db, school, on=today)
    next_menu = await resolve_lunch_menu(db, school, on=next_day)
    lunch_by_day: dict[date, str] = {}
    for m in {x.id: x for x in (next_menu, menu) if x}.values():
        menu_items = (await db.execute(select(LunchMenuItem).where(LunchMenuItem.lunch_menu_id == m.id))).scalars().all()
        lunch_by_day.update({local_date(i.menu_date): i.description for i in menu_items})
    next_label = "Tomorrow" if next_day == today + timedelta(days=1) else _WEEKDAYS[next_day.weekday()]
    next_label_en = next_label
    next_label = i18n_strings.day_label(next_label, next_day.weekday(), lang)
    lunch = TodayLunchOut(
        today=lunch_by_day.get(today) if status != "closed" else None,
        next_label=next_label if lunch_by_day.get(next_day) else None,
        next=lunch_by_day.get(next_day),
        # No link to a menu that's over: "Lunch from the district's monthly
        # menu" beside September's PDF reads as this month's.
        source_pdf_url=menu.source_pdf_url
        if menu and not menu.source_pdf_url.startswith("newsletter:") and any(d >= today for d in lunch_by_day)
        else None,
    )

    now = datetime.now(LOCAL_TZ)
    if now.date() != today:  # an explicit other day: show that day's own weather
        now = datetime.combine(today, time(0), LOCAL_TZ)
    weather_day, weather_status, weather_is_today = pick_weather_day(school, today, status, next_day, day_status(next_day)[0], now)
    weather = await today_weather(school, weather_status, weather_day, lang)
    if weather:
        # Kept English in every language: the frontend compares these and
        # translates them itself (see i18n_strings.localize_weather).
        weather["day_label"] = "Today" if weather_is_today else next_label_en
        weather["date"] = weather_day.isoformat()

    sacc_row = (await db.execute(select(SaccProgram).where(SaccProgram.school_id == school.id))).scalar_one_or_none()
    sacc = (
        TodaySaccOut(
            am_hours=sacc_row.am_hours,
            pm_hours=sacc_row.pm_hours,
            site_phone=sacc_row.site_phone,
            absence_form_url=sacc_row.absence_form_url,
            absence_phone=sacc_row.absence_phone,
        )
        if sacc_row
        else None
    )

    # One contact per role, in display order.
    staff = (
        await db.execute(select(StaffMember).where(StaffMember.school_id == school.id, StaffMember.role.is_not(None)).order_by(StaffMember.full_name))
    ).scalars().all()
    contacts: list[TodayContactOut] = []
    for role, label in CONTACT_ROLES:
        match = next((s for s in staff if s.role == role), None)
        if match:
            contacts.append(TodayContactOut(role=role, label=i18n_strings.contact_label(label, lang), name=match.full_name, email=match.email, phone=match.phone))

    upcoming_items = [
        i
        for i in items
        # Its last day, not its first: a multi-day item (a spirit week, a
        # book fair) used to vanish from here the morning after it began,
        # with most of it still ahead.
        if _item_date_range(i)[-1] >= today and i.category in _UPCOMING_CATEGORIES and not _is_rotation_item(i)
    ][:5]

    # One alert per day and status. Any day the item covers falling in the
    # alert window is enough - a multi-day closure that started before today
    # but is still ongoing (or one starting later in the window) should still
    # surface - and it claims all of those days. One that gives a reason goes
    # first: High School East's own bare "SCHOOL CLOSED" rows for Nov 5 and 6
    # took both days from the district's "SCHOOLS CLOSED - NJEA Convention"
    # (Nov 5-6) whenever they came back first, so East's alerts never said why.
    alert_end = today + timedelta(days=_ALERT_WINDOW_DAYS)
    status_items = [i for i in items if _is_status_item(i) and not other_grades_only(i.title, school.school_type)]
    claimed: set[tuple[date, str]] = set()
    kept: set[str] = set()
    for i in sorted(status_items, key=lambda i: classify_day([i.title])[1] is None):
        kind = classify_day([i.title])[0]
        days = {(d, kind) for d in _item_date_range(i) if today <= d <= alert_end}
        if days - claimed:
            claimed |= days
            kept.add(i.id)
    alert_items = [i for i in status_items if i.id in kept]

    # Single-day items first: a week-long item is on every day of the strip
    # already, and two of them once took the slots a day's own themed event
    # needed ("Earth Respect Day" hidden behind two "Week of Respect" rows).
    week_items = {
        d: sorted(
            (i for i in by_day.get(d, []) if not _is_rotation_item(i) and not _is_status_item(i)),
            key=lambda i: len(_item_date_range(i)) > 1,
        )[:3]
        for d in week
    }

    def status_source(d: date, st: str) -> SchoolContentItem | None:
        """The item whose own title is the day's status label (a closure's
        reason, a delay's wording) - the only labels that aren't fixed text.
        Skips what day_status skips, or a K-8 delay's title could label a high
        school's own in translation. The item that gave the English label,
        not just the first that says closed, or a bare "SCHOOL CLOSED" would
        blank the reason in translation."""
        if st not in ("closed", "delayed"):
            return None
        label = day_status(d)
        return next((i for i in by_day.get(d, []) if not other_grades_only(i.title, school.school_type) and classify_day([i.title]) == label), None)

    # Closed weekdays from today through the alert window, past the week strip
    # (on a Friday, Monday's closure), for the Today page's day-off card.
    days_off = [d for d in (today + timedelta(days=n) for n in range(_ALERT_WINDOW_DAYS + 1)) if day_status(d)[0] == "closed"]

    localized: dict[str, Localized] = {}
    if lang != "en":
        shown = {i.id: i for i in [*upcoming_items, *alert_items, *(i for v in week_items.values() for i in v)]}
        for d in {today, *week, *days_off}:
            src = status_source(d, day_status(d)[0])
            if src:
                shown[src.id] = src
        localized = await apply_translations(db, list(shown.values()), lang)

    def out(i: SchoolContentItem) -> SchoolContentItemOut:
        base = SchoolContentItemOut.model_validate(i, from_attributes=True)
        return localize_out(base, i, localized[i.id]) if i.id in localized else base

    def status_of(d: date) -> tuple[str, str | None]:
        st, lbl = day_status(d)
        if lang == "en":
            return st, lbl
        if st == "early_dismissal":
            return st, i18n_strings.early_dismissal_label(lang)
        src = status_source(d, st)
        loc = localized.get(src.id) if src else None
        if not loc or not loc.translated:
            return st, lbl
        return st, (i18n_strings.strip_closed_prefix(loc.title, lang) if st == "closed" else loc.title)

    upcoming = [out(i) for i in upcoming_items]
    alerts = [out(i) for i in alert_items]

    week_out: list[TodayDayOut] = []
    for d in week:
        st, lbl = status_of(d)
        week_out.append(
            TodayDayOut(
                date=d.isoformat(),
                weekday=i18n_strings.weekday_abbr(d.weekday(), _WEEKDAYS[d.weekday()], lang),
                status=st,
                status_label=lbl,
                rotation_day=rotation(d),
                rotation_blocks=rotation_blocks(d),
                long_blocks=is_long_block(d),
                lunch=lunch_by_day.get(d) if st != "closed" else None,
                items=[out(i) for i in week_items[d]],
            )
        )

    transportation = None
    if school.district_id:
        t_row = (await db.execute(select(DistrictTransportation).where(DistrictTransportation.district_id == school.district_id))).scalar_one_or_none()
        if t_row:
            late = late_bus_for_school(t_row.late_bus_contractors, school.name, school.short_name)
            transportation = TodayTransportationOut(
                office_phone=t_row.office_phone,
                late_bus_phone=late["phone"] if late else None,
                late_bus_contractor=late["contractor"] if late else None,
            )

    # Only meaningful for the real, current moment - a caller (tests,
    # mainly) can pass a different `today` to inspect another date, and
    # "what period is it right now" would be nonsensical against that.
    today_lettered = lettered(today)
    day_blocks = (
        [DayBlockOut(name=b["name"], start_label=_clock_label(b["start"]), end_label=_clock_label(b["end"])) for b in today_lettered[1]]
        if today_lettered
        else None
    )
    next_rot = None
    next_rotation_day = rotation(next_day)
    if next_rotation_day and rotation_blocks(next_day):
        next_rot = NextRotationOut(
            label=next_label,
            rotation_day=next_rotation_day,
            blocks=rotation_blocks(next_day),
            long_blocks=is_long_block(next_day),
        )

    my_specials = await _my_specials(db, school, user_id, rotation_en, today, next_day, next_label, week) if user_id else []
    my_current_classes = await _my_current_classes(db, school, user_id) if user_id else []

    period = None
    if today == datetime.now(LOCAL_TZ).date():
        now = datetime.now(LOCAL_TZ)
        if today_lettered:
            raw = _compute_current_period({"regular": today_lettered[1]}, "open", now)
        elif rotation_blocks(today):
            # A known rotation with no timetable that fits it (a long-block
            # day with an early dismissal): no chip beats a wrong one.
            raw = None
        else:
            raw = _compute_current_period(school.bell_periods, status, now)
        period = CurrentPeriodOut(**raw) if raw else None

    return SchoolTodayOut(
        school=SchoolOut.model_validate(school, from_attributes=True),
        date=today.isoformat(),
        is_school_day=status not in ("weekend", "closed"),
        status=status,
        status_label=status_of(today)[1],
        hours=_hours(school, status, lang),
        rotation_day=rotation(today),
        rotation_blocks=rotation_blocks(today),
        long_blocks=is_long_block(today),
        day_blocks=day_blocks,
        next_rotation=next_rot,
        my_specials=my_specials,
        my_current_classes=my_current_classes,
        current_period=period,
        transportation=transportation,
        lunch=lunch,
        weather=TodayWeatherOut.model_validate(weather) if weather else None,
        sacc=sacc,
        contacts=contacts,
        upcoming=upcoming,
        alerts=alerts,
        week=week_out,
        days_off=[TodayDayOffOut(date=d.isoformat(), label=status_of(d)[1]) for d in days_off],
    )
