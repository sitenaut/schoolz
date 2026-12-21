"""Summer camps on Localz: the bundled camp list -> listings + camp details.

The list (`summer_camps.json`, beside this file) was researched from each
organization's own pages where it says `confirmed`, otherwise from search
results and camp directories, and then rewritten for parents (one town,
ages and grades as numbers, subjects, a one-line summary). It is our own
list, like source `localz`: nothing here fetches a page.

`load()` runs as the `resources.camps` job:

- A program ChildCareNJ or NJ 211 already lists as a camp (same name, same
  town or ZIP) gets its details attached to that listing; the listing stays
  theirs and keeps their fields.
- Any other program becomes our own listing, `source="camps"`, written
  through `ownership.apply_source_fields`, so a field a provider took over
  in the portal is never overwritten, and a hidden listing stays hidden.
- The file is the whole list, so a program that left it is retired: our own
  listing goes inactive (unless a provider manages it) and details attached
  to someone else's listing are removed.
- An unchanged program is skipped by its content hash.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models import CampDetails, ResourceService

from . import ownership, places
from .refresh import _derive, _Orgs, name_key

SOURCE = "camps"
CAMP_CODE = "PL-6400.1500-820"
CAMP_NAME = "Summer Camps"
SUBJECTS = (
    "day-camp", "theatre", "dance", "music", "visual-arts", "stem", "sports", "nature",
    "academic", "faith", "special-needs", "cooking", "other",
)
# Bump when the mapping from a list record to columns changes, so an
# unchanged record is written again rather than skipped by its hash.
NORMALIZE_VERSION = 1
_FREE_MAIL = re.compile(r"@(gmail|yahoo|aol|hotmail|outlook|icloud|comcast|verizon|msn|live)\.", re.I)


@cache
def camp_list() -> list[dict]:
    data = json.loads(Path(__file__).with_name("summer_camps.json").read_text(encoding="utf-8"))
    return list(data["camps"])


def _text(value: Any, limit: int = 600) -> str | None:
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit] or None


def _url(value: Any) -> str | None:
    value = _text(value, 500)
    return value if value and re.match(r"https?://[^\s/]+\.[^\s]+$", value) else None


def _int(value: Any, low: int, high: int) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else None


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _range(low: int | None, high: int | None) -> tuple[int | None, int | None]:
    return (high, low) if low is not None and high is not None and low > high else (low, high)


def subjects(record: dict) -> list[str]:
    picked = [s for s in record.get("subjects") or [] if s in SUBJECTS]
    return [s for s in SUBJECTS if s in picked]


def details(record: dict) -> dict:
    """The camp_details columns for one list record."""
    age_min, age_max = _range(_int(record.get("age_min"), 0, 21), _int(record.get("age_max"), 0, 21))
    grade_min, grade_max = _range(_int(record.get("grade_min"), -1, 12), _int(record.get("grade_max"), -1, 12))
    starts_on, ends_on = _day(record.get("starts_on")), _day(record.get("ends_on"))
    if starts_on and ends_on and starts_on > ends_on:
        starts_on = ends_on = None
    return {
        "season_year": _int(record.get("season_year"), 2000, 2100),
        "subjects": subjects(record),
        "age_min": age_min,
        "age_max": age_max,
        "grade_min": grade_min,
        "grade_max": grade_max,
        "summary": _text(record.get("summary"), 300),
        "ages_text": _text(record.get("ages_text"), 300),
        "dates_text": _text(record.get("dates_text")),
        "hours_text": _text(record.get("hours_text"), 300),
        "price_text": _text(record.get("price_text")),
        "price_notes": _text(record.get("price_notes")),
        "free": record.get("free") is True,
        "financial_aid": record["financial_aid"] if isinstance(record.get("financial_aid"), bool) else None,
        "starts_on": starts_on,
        "ends_on": ends_on,
        "registration_url": _url(record.get("registration_url")),
        "registration_platform": _text(record.get("registration_platform"), 80),
        "registration_opens_on": _day(record.get("registration_opens_on")),
        "registration_opens_text": _text(record.get("registration_opens"), 300),
        "next_season_note": _text(record.get("info_2027"), 300),
        "confirmed": record.get("confirmed") is True,
        "source_urls": [u for u in (_url(x) for x in record.get("source_urls") or []) if u][:3],
        "checked_on": _day(record.get("checked_on")),
    }


def listing_fields(record: dict, camp: dict) -> dict:
    """Our own listing's columns for a program no other source lists."""
    zip5 = record.get("zip") if isinstance(record.get("zip"), str) and re.fullmatch(r"\d{5}", record["zip"]) else None
    point = places.zip_point(zip5)
    email = _text(record.get("email"), 200)
    org = _text(record.get("organization"), 200)
    program = _text(record.get("program_name"), 200)
    fees = camp["price_text"]
    if fees and camp["price_notes"]:
        fees = f"{fees} {camp['price_notes']}"
    return {
        "name": program or org or "Summer camp",
        "organization_name": org,
        "description": camp["summary"],
        "phone": _text(record.get("phone"), 60),
        # General mailboxes only: never a free-mail address, which is usually a person's own.
        "email": email if email and "@" in email and not _FREE_MAIL.search(email) else None,
        "website": _url(record.get("website")),
        "address": _text(record.get("address"), 300),
        "city": _text(record.get("town"), 80),
        "postal_code": zip5,
        "latitude": point[0] if point else None,
        "longitude": point[1] if point else None,
        "hours_text": camp["hours_text"],
        "eligibility_text": camp["ages_text"],
        "fees": fees,
        "cost_kind": "free" if camp["free"] else ("fee" if camp["price_text"] else None),
        "taxonomy_codes": [CAMP_CODE],
        "taxonomy_names": [CAMP_NAME],
        "listed_in_counties": [places.zip_county(zip5) or _text(record.get("county"), 40) or "Camden"],
        "last_assured_on": camp["checked_on"] if camp["confirmed"] else None,
    }


def record_hash(record: dict) -> str:
    return hashlib.sha256(json.dumps([NORMALIZE_VERSION, record], sort_keys=True, default=str).encode()).hexdigest()


def _keys(*names: str | None) -> set[str]:
    """Each name normalized, with and without a parenthetical aside:
    "Camp Creek Run (Project HEAL @ Camp Creek Run)" is also "camp creek run"."""
    keys = set()
    for n in names:
        for variant in (n or "", re.sub(r"\([^)]*\)", " ", n or "")):
            key = name_key(variant)
            if key:
                keys.add(key)
    return keys


def _same_name(ours: set[str], theirs: set[str]) -> bool:
    """Equal, or one is the other's first words and has at least two of
    them ("deptford eventure center" / "deptford eventure center camp
    eventure"). Only ever asked about two listings in the same town."""
    for a in ours:
        for b in theirs:
            short, long_ = (a, b) if len(a) <= len(b) else (b, a)
            if short == long_ or (len(short.split()) >= 2 and long_.startswith(short + " ")):
                return True
    return False


def _same_place(row: ResourceService, record: dict) -> bool:
    town = name_key(record.get("town") or "")
    return bool(
        (town and name_key(row.city or "") == town)
        or (record.get("zip") and (row.postal_code or "")[:5] == record.get("zip"))
    )


async def _other_camp_listings(db: AsyncSession) -> list[ResourceService]:
    """ChildCareNJ / NJ 211 (any source but ours) listings typed as camps."""
    return list(
        (
            await db.execute(
                select(ResourceService).where(
                    ResourceService.source != SOURCE,
                    ResourceService.taxonomy_codes.contains([CAMP_CODE]),
                    ResourceService.status.in_(("active", ownership.HIDDEN)),
                )
            )
        ).scalars()
    )


def _match(record: dict, candidates: list[ResourceService], taken: set[str]) -> ResourceService | None:
    wanted = _keys(record.get("organization"), record.get("program_name"))
    for row in candidates:
        if row.id in taken or not _same_place(row, record):
            continue
        if _same_name(wanted, _keys(row.name, row.organization_name)):
            return row
    return None


async def load(db: AsyncSession, records: list[dict] | None = None) -> dict:
    records = camp_list() if records is None else records
    now = datetime.now().astimezone()
    summary = {"programs": len(records), "new": 0, "changed": 0, "unchanged": 0, "matched": 0, "retired": 0, "skipped": 0}
    existing = {d.source_key: d for d in (await db.execute(select(CampDetails))).scalars()}
    ours = {
        r.source_record_id: r
        for r in (await db.execute(select(ResourceService).where(ResourceService.source == SOURCE))).scalars()
    }
    others = await _other_camp_listings(db)
    taken = {d.resource_service_id for d in existing.values()}
    orgs = _Orgs(db)
    seen: set[str] = set()
    for record in records:
        key = _text(record.get("key"), 120)
        if not key or key in seen or not (record.get("organization") or record.get("program_name")):
            summary["skipped"] += 1
            continue
        seen.add(key)
        digest = record_hash(record)
        current = existing.get(key)
        own = ours.get(key)
        if current is not None and current.content_hash == digest and (own is None or own.status != "inactive"):
            summary["unchanged"] += 1
            continue
        camp = details(record)
        row = None
        if current is not None:
            row = await db.get(ResourceService, current.resource_service_id)
        if row is None:
            row = _match(record, others, taken)
            if row is not None:
                summary["matched"] += 1
        if row is None or row.source == SOURCE:
            values = listing_fields(record, camp)
            org = await orgs.get({"name": values["organization_name"] or values["name"], "url": values["website"]})
            if org is not None and org.id is None:
                await db.flush()
            if row is None:
                row = own or ResourceService(source=SOURCE, source_record_id=key, first_seen_at=now)
                if own is None:
                    db.add(row)
                    ours[key] = row
            managed = ownership.is_managed(row)
            await ownership.apply_source_fields(db, row, values, SOURCE)
            if not managed:
                row.organization_id = org.id if org else None
            row.last_seen_at = now
            row.detail_fetched_at = now
            if row.status != ownership.HIDDEN:
                row.status = "active"
            _derive(row)
            await db.flush()
        if current is None:
            current = CampDetails(resource_service_id=row.id, source_key=key)
            db.add(current)
            existing[key] = current
            summary["new"] += 1
        else:
            summary["changed"] += 1
        current.resource_service_id = row.id
        current.assign(camp)
        current.content_hash = digest
        taken.add(row.id)
    gone = [k for k in existing if k not in seen]
    if gone and records:
        gone_ids = [existing[k].resource_service_id for k in gone]
        await db.execute(delete(CampDetails).where(CampDetails.source_key.in_(gone)))
        await db.execute(
            update(ResourceService)
            .where(
                ResourceService.source == SOURCE,
                ResourceService.id.in_(gone_ids),
                ResourceService.status == "active",
                func.cardinality(ResourceService.provider_owned_fields) == 0,
            )
            .values(status="inactive")
        )
        summary["retired"] = len(gone)
    await db.commit()
    return summary


# ---- API shapes (routers/camps.py, and the `camp` block of GET /resources/{id}) ----


class CampFields(BaseModel):
    has_details: bool = False
    subjects: list[str] = []
    age_min: int | None = None
    age_max: int | None = None
    grade_min: int | None = None
    grade_max: int | None = None
    summary: str | None = None
    ages_text: str | None = None
    dates_text: str | None = None
    hours_text: str | None = None
    price_text: str | None = None
    price_notes: str | None = None
    free: bool = False
    financial_aid: bool | None = None
    season_year: int | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    registration_url: str | None = None
    registration_opens_on: date | None = None
    registration_opens_text: str | None = None
    next_season_note: str | None = None
    confirmed: bool = False


class CampDetailOut(CampFields):
    source_urls: list[str] = []
    checked_on: date | None = None


def camp_fields(details: CampDetails | None) -> dict:
    if details is None:
        return {}
    return {
        "has_details": True,
        **{name: getattr(details, name) for name in CampFields.model_fields if name != "has_details"},
        "subjects": list(details.subjects or []),
    }


def is_camp(row: ResourceService, details: CampDetails | None) -> bool:
    """Whether a listing is a summer camp: the camp list covers it, or
    another source typed it as one. The same rule as the camps page's query
    (`routers/camps._is_camp`); change them together."""
    return details is not None or CAMP_CODE in (row.taxonomy_codes or [])


def camp_detail(details: CampDetails | None) -> CampDetailOut | None:
    """The `camp` block of `GET /resources/{id}`."""
    if details is None:
        return None
    return CampDetailOut(
        **camp_fields(details), source_urls=list(details.source_urls or []), checked_on=details.checked_on
    )
