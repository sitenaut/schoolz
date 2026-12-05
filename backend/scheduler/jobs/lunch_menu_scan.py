from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import District, LunchMenu, LunchMenuItem, School
from scheduler.errors import record_parse_issue
from scheduler.registry import register_job
from services.lunch_menu import discover_current_menus, parse_menu_pdf

# Menus stored before this had their partial first week dropped by the parser
# (Cherry Hill's October menu lost Oct 1-2); there is no admin path to delete a
# stored menu, so one older than this is re-parsed in place on its next scan.
_REPARSE_BEFORE = datetime(2026, 10, 1, 5, 30, tzinfo=UTC)
_TZ = ZoneInfo("America/New_York")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def _label(entry: dict) -> str:
    return " ".join(str(entry[k]) for k in ("school_type", "meal_type", "period_label") if entry.get(k))


def _today() -> date:
    return datetime.now(_TZ).date()


async def _has_current_month_lunch(db: AsyncSession, district_id: str, today: date) -> bool:
    """Whether any stored lunch day for this district falls in this month.
    Without this check a district that never posted the new month's PDF kept
    re-finding last month's, "0 newly parsed", status success - Eastern and
    Laurel Springs served September into October with nothing in Scans."""
    start = datetime.combine(today.replace(day=1), time(0), _TZ)
    end = datetime.combine((today.replace(day=28) + (date.resolution * 4)).replace(day=1), time(0), _TZ)
    count = (
        await db.execute(
            select(func.count(LunchMenuItem.id))
            .join(LunchMenu, LunchMenu.id == LunchMenuItem.lunch_menu_id)
            .where(LunchMenu.district_id == district_id, LunchMenu.meal_type == "lunch",
                   LunchMenuItem.menu_date >= start, LunchMenuItem.menu_date < end)
        )
    ).scalar_one()
    return count > 0


@register_job(
    kind="lunch_menu.scan",
    default_name="Lunch/breakfast menu scan",
    default_cron="0 */12 * * *",  # every 12h - a public-source scan, kept fresh like the other non-Smore scans
    description="Discovers and parses a district's current breakfast/lunch menu PDFs, per school type.",
    param_schema={"type": "object", "properties": {"district_id": {"type": "string"}}, "required": ["district_id"]},
)
async def run(db: AsyncSession, params: dict) -> str | None:
    district_id = params.get("district_id")
    if not district_id:
        return "no district_id in params - nothing to do"

    district = (await db.execute(select(District).where(District.id == district_id))).scalar_one_or_none()
    if not district:
        return f"district {district_id} no longer exists"
    if not district.food_services_menu_url:
        return "district has no food_services_menu_url configured"

    schools = [
        {"id": s.id, "name": s.name, "short_name": s.short_name, "school_type": s.school_type}
        for s in (await db.execute(select(School).where(School.district_id == district.id))).scalars()
    ]
    school_types = sorted({s["school_type"] for s in schools if s["school_type"]})
    discovered = await discover_current_menus(district.food_services_menu_url, school_types=school_types, schools=schools)
    if not discovered:
        return "WARNING[no_menu_pdfs]: no menu PDFs found on the food-services page"
    new_menus = 0
    empty: list[str] = []
    dead: list[str] = []
    parsed_days: dict[str, list[dict] | None] = {}  # one PDF can serve several school types; None = gone
    for entry in discovered:
        if entry.get("dead"):
            dead.append(_label(entry))
            continue
        # A file named for one school (Swedesboro's Hill, Franklin's Janvier)
        # is that school's own menu, which outranks the district's.
        owner = (
            (LunchMenu.school_id == entry["school_id"])
            if entry.get("school_id")
            else (LunchMenu.district_id == district.id) & (LunchMenu.school_type == entry["school_type"])
        )
        existing = await db.execute(
            select(LunchMenu).where(owner, LunchMenu.meal_type == entry["meal_type"], LunchMenu.source_pdf_url == entry["pdf_url"])
        )
        stored = existing.scalar_one_or_none()
        if stored and stored.parsed_at >= _REPARSE_BEFORE:
            continue  # already parsed this exact PDF

        parse_key = f"{entry['pdf_url']}|{entry['meal_type']}"
        if parse_key not in parsed_days:
            try:
                parsed_days[parse_key] = await parse_menu_pdf(entry["pdf_url"], entry["period_label"], entry["meal_type"])
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in (404, 410):
                    raise
                # One dead link on the page (Willingboro's "Elementary
                # Breakfast", December 2026) failed the whole scan, so none
                # of the district's other menus were read either.
                parsed_days[parse_key] = None
        days = parsed_days[parse_key]
        if days is None:
            dead.append(_label(entry))
            continue
        if not days:
            record_parse_issue("lunch_menu.scan", "menu_parse_empty", url=entry["pdf_url"][:200], school_type=entry["school_type"])
            empty.append(f"{entry['school_type']} {entry['meal_type']} {entry['period_label']}")
            continue

        if stored:
            menu = stored
            menu.parsed_at = datetime.now(UTC)
            await db.execute(delete(LunchMenuItem).where(LunchMenuItem.lunch_menu_id == menu.id))
        else:
            menu = LunchMenu(
                **({"school_id": entry["school_id"]} if entry.get("school_id") else {"district_id": district.id, "school_type": entry["school_type"]}),
                meal_type=entry["meal_type"],
                period_label=entry["period_label"],
                source_pdf_url=entry["pdf_url"],
            )
            db.add(menu)
        await db.flush()
        # The model can list one date twice (Kingsway's HS menu); one row per
        # date is a constraint, so a repeat's dishes join the first's.
        by_date: dict = {}
        for day in days:
            if day["date"] in by_date:
                first = by_date[day["date"]]
                if day["description"] and day["description"] not in first["description"]:
                    first["description"] = f"{first['description']}; {day['description']}"
                continue
            by_date[day["date"]] = dict(day)
        for day in by_date.values():
            db.add(LunchMenuItem(lunch_menu_id=menu.id, menu_date=day["date"], description=day["description"], notes=day.get("notes")))
        new_menus += 1

    summary = f"found {len(discovered)} menu(s), {new_menus} newly parsed"
    if dead:
        summary += f"; the page links files that aren't there: {', '.join(dead)}"
    today = _today()
    # July/August have no school lunch to publish, so no warning then.
    if today.month not in (7, 8) and not await _has_current_month_lunch(db, district.id, today):
        summary += f"; the newest lunch menu on the page isn't {_MONTHS[today.month - 1]}'s"
        if not empty:
            return f"WARNING[menu_out_of_date]: {summary}"
    if empty:
        # An empty parse used to be skipped silently, so a month that never got stored still read as success.
        return f"WARNING[menu_parse_empty]: {summary}; nothing parsed from: {', '.join(empty)}"
    if dead:
        return f"WARNING[menu_link_dead]: {summary}"
    return summary
