"""Scheduled jobs for summer camps on Localz (resources/camps.py).

- `resources.camps` loads the camp list bundled with the app. It reads no
  website, so it is cheap: weekly, and after a deploy that changes the list
  an admin can run it now.
- `resources.camp_reminders` emails people who asked to be reminded about a
  camp: the day before its registration opens (until a week after), and
  when it posts a newer summer than the one shown when they asked. One
  email per person per run, listing every camp that is due.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import CampDetails, CampReminder, ResourceService, User
from resources import camps, portal
from resources.portal_mail import SIGN_OFF
from scheduler.registry import register_job
from services import mailer
from sites import camps_site_name, listing_path, page_url

# Ask a day ahead: popular camps fill on the morning registration opens.
OPENS_AHEAD_DAYS = 1
OPENS_LATE_DAYS = 7


def current_season(day: date) -> int:
    """The summer ahead: this year's until September, then next year's."""
    return day.year if day.month < 9 else day.year + 1


def _opens_due(reminder: CampReminder, details: CampDetails, day: date) -> bool:
    opens = details.registration_opens_on
    if opens is None or not (opens - timedelta(days=OPENS_AHEAD_DAYS) <= day <= opens + timedelta(days=OPENS_LATE_DAYS)):
        return False
    if reminder.created_at.date() > opens:
        return False  # set after it opened: the page already said so
    # Once per opening; a later season's opening is a new one.
    return reminder.opens_sent_on is None or reminder.opens_sent_on < opens - timedelta(days=60)


def _posted_due(reminder: CampReminder, details: CampDetails, day: date) -> bool:
    season = details.season_year
    return season is not None and season >= current_season(day) and season > (reminder.season_year or 0)


def _line(service: ResourceService, details: CampDetails, opens: bool, posted: bool, day: date) -> str:
    """One list item; mail_html links "- text: URL" (the camp's page, which
    has the Register button and today's details)."""
    where = f" ({service.city})" if service.city else ""
    parts = []
    if opens and details.registration_opens_on:
        when = details.registration_opens_on
        parts.append(f"registration {'opens' if when >= day else 'opened'} {when.strftime('%A, %B')} {when.day}")
    if posted:
        parts.append(f"summer {details.season_year} details are posted")
    return f"- {service.name}{where}, {' and '.join(parts)}: {page_url(listing_path(service.id, is_camp=True))}"


async def queue_reminders(db: AsyncSession, day: date) -> dict:
    rows = (
        await db.execute(
            select(CampReminder, CampDetails, ResourceService, User.email)
            .join(CampDetails, CampDetails.resource_service_id == CampReminder.resource_service_id)
            .join(ResourceService, ResourceService.id == CampReminder.resource_service_id)
            .join(User, User.id == CampReminder.user_id)
            .where(ResourceService.status == "active")
        )
    ).all()
    due: dict[tuple[str, str], list[str]] = defaultdict(list)
    for reminder, details, service, email in rows:
        opens, posted = _opens_due(reminder, details, day), _posted_due(reminder, details, day)
        if not (opens or posted) or not email:
            continue
        due[(reminder.user_id, email)].append(_line(service, details, opens, posted, day))
        if opens:
            reminder.opens_sent_on = day
        if posted:
            reminder.posted_sent_on = day
            reminder.season_year = details.season_year
    for (user_id, email), lines in due.items():
        body = (
            f"Hello,\n\nSummer camps you asked {camps_site_name()} to remind you about:\n\n"
            + "\n".join(lines)
            + "\n\nTo stop a reminder, open the camp's page and tap \"Reminder on - tap to stop\"."
            + f"\n\nAll your camp reminders:\n{page_url('/localz/camps')}"
            + SIGN_OFF
        )
        mailer.queue(db, kind="camp_reminder", to=email, subject="Summer camp reminder", body=body,
                     user_id=user_id, expires_in=timedelta(days=3))
    await db.commit()
    return {"emails": len(due), "camps": sum(len(v) for v in due.values())}


@register_job(
    kind="resources.camps",
    default_name="Localz: summer camps",
    default_cron="41 6 * * 1",
    description="Loads the summer camp list bundled with the app (resources/summer_camps.json) into Localz.",
)
async def run_load(db: AsyncSession, params: dict) -> str | None:
    summary = await camps.load(db)
    if not summary["programs"]:
        return "WARNING: the bundled camp list is empty"
    return json.dumps(summary)


@register_job(
    kind="resources.camp_reminders",
    default_name="Localz: summer camp reminders",
    default_cron="5 8 * * *",
    description="Emails people who asked to be reminded when a camp's registration opens or its next summer is posted.",
)
async def run_reminders(db: AsyncSession, params: dict) -> str | None:
    summary = await queue_reminders(db, portal.today())
    summary["send"] = await mailer.send_pending(limit=200)
    return json.dumps(summary)
