"""Summer camps on Localz: the bundled camp list -> listings + camp details.

The list (`summer_camps.json`, beside this file) was researched from each
organization's own pages where it says `confirmed`, otherwise from search
results and camp directories, and then rewritten for parents (one town,
ages and grades as numbers, subjects, a one-line summary). It is our own
list, like source `localz`: nothing here fetches a page.

`load()` runs as the `resources.camps` job:

- Every program is our own listing, `source="camps"`, written through
  `ownership.apply_source_fields`, so a field a provider took over in the
  portal is never overwritten, and a hidden listing stays hidden.
- A record's `merges` names the other listings of the same camp, as
  `<source>:<source_record_id>`: ChildCareNJ's or NJ 211's, or one of ours
  under a key the list no longer has. Those are merged into the camp's
  listing, and their pages open it. Only what the list names is merged. A
  name match alone once put four camps' details on another program's
  listing; it's now only reported (`possible_duplicates`).
- The file is the whole list, so a program that left it is retired, and a
  listing no record names any more goes back to how its source has it.
- An unchanged program is skipped by its content hash.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models import CampDetails, CampReminder, ProviderMembership, ResourceService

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


# Names half the camps have, which say nothing about which camp it is.
_GENERIC_NAME = re.compile(r"(summer|day|youth|kids|the|camps?|programs?|enrichment|and|\s)+")


def _keys(*names: str | None) -> set[str]:
    """Each name normalized, with and without a parenthetical aside:
    "Camp Creek Run (Project HEAL @ Camp Creek Run)" is also "camp creek run"."""
    keys = set()
    for n in names:
        for variant in (n or "", re.sub(r"\([^)]*\)", " ", n or "")):
            key = name_key(variant)
            if key and not _GENERIC_NAME.fullmatch(key):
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


async def _possible_duplicates(db: AsyncSession, records: list[dict]) -> list[str]:
    """Another source's camp listings on show that look like one of our
    camps, for whoever keeps the list to check. Some are different programs
    of the same organization, so nothing acts on this."""
    others = (
        await db.execute(
            select(ResourceService).where(
                ResourceService.source != SOURCE,
                ResourceService.taxonomy_codes.contains([CAMP_CODE]),
                ResourceService.status == "active",
            )
        )
    ).scalars()
    found = []
    for row in others:
        theirs = _keys(row.name, row.organization_name)
        for record in records:
            if _same_place(row, record) and _same_name(_keys(record.get("organization"), record.get("program_name")), theirs):
                found.append(f"{row.source}:{row.source_record_id} {row.name} ~ {record['key']}")
                break
    return found


async def _listings_named(db: AsyncSession, refs: set[str]) -> dict[str, ResourceService]:
    """The listings behind `<source>:<source_record_id>` names."""
    by_source: dict[str, list[str]] = defaultdict(list)
    for ref in refs:
        source, _, record_id = ref.partition(":")
        by_source[source].append(record_id)
    found = {}
    for source, ids in by_source.items():
        rows = await db.execute(
            select(ResourceService).where(ResourceService.source == source, ResourceService.source_record_id.in_(ids))
        )
        for row in rows.scalars():
            found[f"{source}:{row.source_record_id}"] = row
    return found


async def _move_reminders(db: AsyncSession, old_id: str, new_id: str) -> None:
    has = select(CampReminder.user_id).where(CampReminder.resource_service_id == new_id)
    await db.execute(
        delete(CampReminder)
        .where(CampReminder.resource_service_id == old_id, CampReminder.user_id.in_(has))
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        update(CampReminder)
        .where(CampReminder.resource_service_id == old_id)
        .values(resource_service_id=new_id)
        .execution_options(synchronize_session=False)
    )


async def _merge(db: AsyncSession, records: list[dict], listing_ids: dict[str, str], summary: dict) -> None:
    """Point every listing a record's `merges` names at that camp's listing,
    and give back any the list no longer names."""
    into = {ref: listing_ids[r["key"]] for r in records if r.get("key") in listing_ids for ref in r.get("merges") or []}
    rows = await _listings_named(db, set(into))
    claimed = set((await db.execute(select(ProviderMembership.service_id))).scalars())
    merged = set()
    for ref, target_id in into.items():
        row = rows.get(ref)
        if row is None or row.id == target_id or row.status == ownership.HIDDEN:
            continue
        if ownership.is_managed(row) or row.id in claimed:
            # Its provider keeps it current: a person decides, not the list.
            summary["merge_skipped"].append(ref)
            continue
        merged.add(row.id)
        if row.status != ownership.MERGED or row.merged_into_id != target_id:
            row.status = ownership.MERGED
            row.merged_into_id = target_id
            summary["merged"] += 1
            await _move_reminders(db, row.id, target_id)
    released = await db.execute(
        select(ResourceService).where(
            or_(ResourceService.status == ownership.MERGED, ResourceService.merged_into_id.is_not(None)),
            ResourceService.id.not_in(merged),
        )
    )
    for row in released.scalars():
        if row.status != ownership.HIDDEN:  # hidden after it was merged
            row.status = "inactive" if row.source == SOURCE else "active"
        row.merged_into_id = None
        summary["unmerged"] += 1


async def _retire(db: AsyncSession, gone: list[CampDetails]) -> None:
    ids = [d.resource_service_id for d in gone]
    await db.execute(delete(CampDetails).where(CampDetails.source_key.in_([d.source_key for d in gone])))
    await db.execute(
        update(ResourceService)
        .where(
            ResourceService.source == SOURCE,
            ResourceService.id.in_(ids),
            ResourceService.status == "active",
            func.cardinality(ResourceService.provider_owned_fields) == 0,
        )
        .values(status="inactive")
    )


async def load(db: AsyncSession, records: list[dict] | None = None) -> dict:
    records = camp_list() if records is None else records
    now = datetime.now().astimezone()
    summary: dict[str, Any] = {
        "programs": len(records), "new": 0, "changed": 0, "unchanged": 0, "retired": 0, "skipped": 0,
        "merged": 0, "unmerged": 0, "merge_skipped": [], "possible_duplicates": [],
    }
    existing = {d.source_key: d for d in (await db.execute(select(CampDetails))).scalars()}
    ours = {
        r.source_record_id: r
        for r in (await db.execute(select(ResourceService).where(ResourceService.source == SOURCE))).scalars()
    }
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
        row = ours.get(key)
        if (
            current is not None
            and row is not None
            and current.resource_service_id == row.id
            and current.content_hash == digest
            and row.status in ("active", ownership.HIDDEN)
        ):
            summary["unchanged"] += 1
            continue
        camp = details(record)
        values = listing_fields(record, camp)
        org = await orgs.get({"name": values["organization_name"] or values["name"], "url": values["website"]})
        if org is not None and org.id is None:
            await db.flush()
        if row is None:
            row = ResourceService(source=SOURCE, source_record_id=key, first_seen_at=now)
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
            row.merged_into_id = None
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
    await db.flush()
    gone = [d for k, d in existing.items() if k not in seen]
    if gone and records:
        await _retire(db, gone)
        summary["retired"] = len(gone)
    if records:
        listing_ids = {k: d.resource_service_id for k, d in existing.items() if k in seen}
        await _merge(db, [r for r in records if r.get("key") in seen], listing_ids, summary)
        await db.flush()
        summary["possible_duplicates"] = await _possible_duplicates(db, [r for r in records if r.get("key") in seen])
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
