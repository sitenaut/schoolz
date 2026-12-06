"""Checks: questions a person answers by looking (models.Check).

Each kind names the one school field an answer may write and how an answer
is tested before it is saved. The person sees the test's result and confirms
it; the test is what lets a helper's answer go live without an admin reading
it first. An answer the test can't vouch for waits for an admin instead."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from models import District, School
from services import fdmealplanner

_ET = ZoneInfo("America/New_York")
_LUNCH = 2
# A holiday break is a week or more with no menu, so look either side of today.
_DAYS_BACK = 14
_DAYS_AHEAD = 21
_DAYS_SHOWN = 5


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    question: str
    field: str  # the one School column an answer writes


KINDS: dict[str, Kind] = {
    "fd_menu": Kind("fd_menu", "FD MealPlanner menu", "Which menu on FD MealPlanner is this school's?", "fdmealplanner_location"),
}

_ID_PARAMS = ("tenantId", "accountId", "locationId")
# Words every school and district name shares, which say nothing about which one it is.
_COMMON_WORDS = frozenset(
    "school schools elementary middle high public district township regional board education academy center early childhood "
    "primary intermediate junior senior memorial borough city county the and of".split()
)


def parse_fd_answer(text: str) -> str | None:
    """`tenant/account/location` from what a person pasted: the three numbers
    themselves, or the address of the school's menu page, which carries them
    as tenantId, accountId and locationId."""
    text = (text or "").strip()
    numbers = [part.strip() for part in text.split("/")]
    if len(numbers) == 3 and all(n.isascii() and n.isdigit() for n in numbers):
        return "/".join(numbers)
    found = []
    for name in _ID_PARAMS:
        match = re.search(rf"[?&#/]{name}=(\d+)", text, re.IGNORECASE)
        if not match:
            return None
        found.append(match.group(1))
    return "/".join(found)


def _words(*names: str | None) -> set[str]:
    return {w for name in names for w in re.findall(r"[a-z]{3,}", (name or "").lower()) if w not in _COMMON_WORDS}


def names_agree(account_name: str | None, school: School, district: District | None) -> bool:
    """Does the site's own name for the account share a telling word with the
    school's or its district's? One account can be a school or a whole
    district, so either counts."""
    return bool(_words(account_name) & _words(school.name, school.short_name, district.name if district else None))


async def try_fd_menu(school: School, district: District | None, text: str, client: httpx.AsyncClient | None = None) -> dict:
    """What a pasted answer leads to: the ids read from it, what the menu
    site calls them, and the lunches it lists. `problem` is set, in words
    for the person, when the answer can't be saved."""
    location = parse_fd_answer(text)
    if not location:
        return {
            "ok": False,
            "problem": "That doesn't have the three numbers in it. Paste the address of the school's menu page: it has tenantId, accountId and locationId in it.",
        }
    today = datetime.now(_ET).date()
    tenant, account, site = location.split("/")
    parts = (tenant, account, site)
    try:
        if client is None:
            async with httpx.AsyncClient(timeout=20) as own:
                preview = await fdmealplanner.fetch_preview(own, parts, _LUNCH, today - timedelta(days=_DAYS_BACK), today + timedelta(days=_DAYS_AHEAD))
        else:
            preview = await fdmealplanner.fetch_preview(client, parts, _LUNCH, today - timedelta(days=_DAYS_BACK), today + timedelta(days=_DAYS_AHEAD))
    except httpx.HTTPError:
        return {"ok": False, "location": location, "problem": "The menu site didn't answer. Try again in a minute."}
    if preview is None:
        return {"ok": False, "location": location, "problem": "The menu site has no lunch menu for those numbers. Check that the address is the school's own menu page."}
    days = sorted(preview["days"].items())
    upcoming = [d for d in days if d[0] >= today]
    shown = upcoming[:_DAYS_SHOWN] or days[-_DAYS_SHOWN:]
    return {
        "ok": True,
        "problem": None,
        "location": location,
        "account_name": preview["account_name"],
        "menu_name": preview["menu_name"],
        "grades": preview["grades"],
        "calendar_url": fdmealplanner.calendar_url(*parts, _LUNCH),
        "days": [{"date": day.isoformat(), "items": items} for day, items in shown],
        "names_agree": names_agree(preview["account_name"], school, district),
    }
