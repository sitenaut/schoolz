"""Federal programs that reach families (SAM.gov assistance listings) and the
NJ organizations that receive their money (USAspending): docs/LOCALZ_DESIGN.md,
"Federal programs adapter".

Neither source becomes a listing by itself. A SAM listing describes a program
(objective, who it's for), never an NJ place, hours or an NJ income limit; it
gives `program_rules` and the program cards a stable id (the ALN) and the
official text. A USAspending recipient is an organization paid to run one of
these programs in NJ; one that Localz doesn't list yet becomes a suggestion
for a reviewer ("Possible missing providers"), never a listing.

**The SAM key goes in the `X-Api-Key` header, never the URL.** SAM's
documentation shows only `?api_key=`, but the gateway takes the header
(checked with the owner's key, 2026-12-03). A URL is what OTel's HTTP spans,
httpx's request log and httpx's error messages carry, so a key in the query
string would reach traces, logs and job runs. Errors raised here still
name the path only, and `raise_for_status()` is never used.

USAspending needs no key.

`refresh_federal` (bottom) is the job's whole run. It writes only
`federal_programs` and `federal_recipients`, never a listing, which is why
this module is outside the Localz semgrep rules on listing writes
(.semgrep/localz.yml); a listing write never belongs here.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import FederalProgram, FederalRecipient, ResourceOrganization, ResourceService
from scheduler import progress

from .nj211 import USER_AGENT

logger = logging.getLogger(__name__)

SAM_URL = "https://api.sam.gov/assistance-listings/v1/search"
SAM_PATH = "/assistance-listings/v1/search"
USASPENDING_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
USASPENDING_PATH = "/api/v2/search/spending_by_award/"

# Part of every hash: bump it when `program_fields()` or `recipients()`
# changes, so the next run rewrites rows whose source didn't change.
NORMALIZE_VERSION = 1

# The programs Localz cares about. Every number and title was checked
# against USAspending's assistance listing list (/api/v2/autocomplete/cfda/)
# when it was added; check a new one the same way.
FAMILY_ALNS: dict[str, str] = {
    # Food
    "10.551": "Supplemental Nutrition Assistance Program (SNAP)",
    "10.561": "SNAP state administration (outreach and SNAP-Ed)",
    "10.557": "WIC",
    "10.555": "National School Lunch Program",
    "10.553": "School Breakfast Program",
    "10.559": "Summer Food Service Program for Children",
    "10.646": "Summer EBT for Children (SUN Bucks)",
    "10.558": "Child and Adult Care Food Program",
    "10.565": "Commodity Supplemental Food Program",
    "10.568": "The Emergency Food Assistance Program (TEFAP), administration",
    "10.569": "The Emergency Food Assistance Program (TEFAP), food",
    "97.024": "Emergency Food and Shelter National Board Program",
    # Bills, cash, community action
    "93.568": "Low Income Home Energy Assistance Program (LIHEAP)",
    "81.042": "Weatherization Assistance for Low-Income Persons",
    "93.558": "Temporary Assistance for Needy Families (TANF)",
    "93.569": "Community Services Block Grant",
    # Kids
    "93.600": "Head Start",
    "93.575": "Child Care and Development Block Grant",
    "93.596": "Child Care and Development Fund, mandatory and matching",
    "93.870": "Maternal, Infant and Early Childhood Home Visiting",
    "93.590": "Community-Based Child Abuse Prevention",
    "84.181": "Early intervention for infants and toddlers (IDEA Part C)",
    "84.287": "21st Century Community Learning Centers (after school)",
    # Health
    "93.224": "Health Center Program",
    "93.778": "Medicaid",
    "93.767": "Children's Health Insurance Program (CHIP)",
    # Housing and homelessness
    "14.231": "Emergency Solutions Grant",
    "14.267": "Continuum of Care",
    "14.871": "Section 8 Housing Choice Vouchers",
    "93.150": "Projects for Assistance in Transition from Homelessness (PATH)",
}

# Block, formula and project grants and cooperative agreements: money an
# organization receives to run a program. Leaves out direct payments to
# individuals, loans and insurance; FFATA never reports a subaward to an
# individual either.
GRANT_TYPES = ["02", "03", "04", "05"]
# School Lunch and Breakfast pay every school food authority in the state
# (14,544 NJ subgrants since October 2023, nearly every subgrant there is):
# schools, which schoolz already tracks, never a missing provider. Their
# programs are still read from SAM; only the recipient search skips them.
NOT_SEARCHED_FOR_RECIPIENTS = {"10.555", "10.553"}
# Three years, not two: USAspending's NJ subgrants all but stop after
# November 2024 (11,464 in FY2024, 3,455 in October-November 2024, 60 since,
# none in FY2026 as of December 2026), when subaward reporting moved from
# FSRS to SAM.gov. Rows already stored are never deleted, so a recipient
# found once stays found as the window moves on.
RECIPIENT_WINDOW_DAYS = 1095
PAGE_SIZE = 100
MAX_PAGES = 100
# Award ids kept per recipient row, so `raw` stays small.
MAX_AWARDS_KEPT = 20

AWARD_FIELDS = [
    "Award ID", "Recipient Name", "Recipient UEI", "Award Amount", "Start Date", "End Date",
    "CFDA Number", "Recipient Location", "Awarding Agency",
]
SUBAWARD_FIELDS = [
    "Sub-Award ID", "Sub-Awardee Name", "Sub-Recipient UEI", "Sub-Award Date", "Sub-Award Amount",
    "Prime Award ID", "Prime Recipient Name", "Sub-Recipient Location", "Assistance Listing", "Awarding Agency",
]


class KeyMissing(Exception):
    """SAM_GOV_API_KEY isn't set."""


class KeyRejected(Exception):
    """SAM's gateway refused the key: wrong or, most likely, expired
    (personal public keys last 90 days). It answers an empty 404, not the
    401 its documentation lists; 401 and 403 count too."""


class RateLimited(Exception):
    """SAM answered 429: the day's requests are used up."""


class SourceError(Exception):
    """A request failed. The message names the path only, never the URL."""


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("name") or value.get("description") or value.get("value")
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value).strip()
    return text or None


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps([NORMALIZE_VERSION, value], sort_keys=True, default=str).encode()).hexdigest()


# ---- SAM.gov ---------------------------------------------------------------


class SamClient:
    """One assistance listing at a time (`assistanceListingId`), about 30
    requests a week against the owner's 1,000 a day."""

    def __init__(self, api_key: str | None, http: httpx.AsyncClient | None = None):
        if not api_key:
            raise KeyMissing("SAM_GOV_API_KEY is not set")
        self._key = api_key
        self._http = http
        self._owns = http is None
        self.requests = 0

    async def __aenter__(self) -> SamClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT})
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns and self._http is not None:
            await self._http.aclose()

    async def listing(self, aln: str) -> dict | None:
        """The listing for `aln`, active or not, or None when SAM has none
        by that number (a 200 with no records)."""
        assert self._http is not None
        self.requests += 1
        try:
            res = await self._http.get(
                SAM_URL,
                params={"assistanceListingId": aln, "status": "ALL", "pageSize": 10},
                # Anything but hal+json is a 406.
                headers={"X-Api-Key": self._key, "Accept": "application/hal+json"},
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"{type(exc).__name__} on {SAM_PATH}") from None
        if res.status_code in (401, 403, 404):
            raise KeyRejected(f"HTTP {res.status_code} on {SAM_PATH}")
        if res.status_code == 429:
            raise RateLimited(f"HTTP 429 on {SAM_PATH}")
        if res.status_code != 200:
            raise SourceError(f"HTTP {res.status_code} on {SAM_PATH} for {aln}")
        try:
            data = res.json()
        except ValueError:
            raise SourceError(f"not JSON from {SAM_PATH} for {aln}") from None
        for item in data.get("assistanceListingsData") or []:
            if isinstance(item, dict) and str(item.get("assistanceListingId") or "").strip() == aln:
                return item
        return None


def _assistance_types(listing: dict) -> list[str]:
    names: set[str] = set()
    obligations = _dict(listing.get("financialInformation")).get("obligations") or []
    for ob in obligations if isinstance(obligations, list) else []:
        name = _clean(_dict(ob).get("assistanceType"))
        if name:
            names.add(name)
    return sorted(names)


def program_fields(listing: dict) -> dict[str, Any]:
    """A SAM listing as `federal_programs` columns. Eligibility text is kept
    word for word: it's the official wording, and NJ's own rules come from
    NJ pages, never from here."""
    org = _dict(listing.get("federalOrganization"))
    overview = _dict(listing.get("overview"))
    criteria = _dict(listing.get("criteriaForApplying"))
    status = (_clean(listing.get("status")) or "").lower()
    return {
        "title": _clean(listing.get("title")),
        "popular_name": _clean(listing.get("popularLongName")) or _clean(listing.get("popularShortName")),
        "agency": _clean(org.get("agency")) or _clean(org.get("department")),
        "objective": _clean(overview.get("objective")),
        "beneficiary_eligibility": _clean(_dict(criteria.get("beneficiary")).get("description")),
        "applicant_eligibility": _clean(_dict(criteria.get("applicant")).get("description")),
        "assistance_types": _assistance_types(listing),
        "status": "inactive" if status in ("inactive", "archived") else "active",
        "website": _clean(listing.get("programWebPage")),
        "sam_program_id": _clean(listing.get("programId")),
        "published_at": _clean(listing.get("publishedDate")),
    }


def listing_hash(listing: dict) -> str:
    return _digest(listing)


# ---- USAspending -----------------------------------------------------------


def recipient_alns(alns: list[str]) -> list[str]:
    return [a for a in alns if a not in NOT_SEARCHED_FOR_RECIPIENTS]


class UsaspendingClient:
    """NJ grants and subgrants for a set of ALNs, a page of 100 at a time
    (16 requests for three years of the 28 searched programs, 2026-12-03)."""

    def __init__(self, http: httpx.AsyncClient | None = None):
        self._http = http
        self._owns = http is None
        self.requests = 0

    async def __aenter__(self) -> UsaspendingClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=60, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns and self._http is not None:
            await self._http.aclose()

    async def page(self, level: str, alns: list[str], start: date, end: date, page: int) -> tuple[list[dict], bool]:
        """One page of `level` ("awards" or "subawards"); returns (rows, has_next)."""
        assert self._http is not None
        subawards = level == "subawards"
        body = {
            "spending_level": level,
            "filters": {
                "program_numbers": alns,
                "place_of_performance_locations": [{"country": "USA", "state": "NJ"}],
                "award_type_codes": GRANT_TYPES,
                "time_period": [{"start_date": start.isoformat(), "end_date": end.isoformat()}],
            },
            "fields": SUBAWARD_FIELDS if subawards else AWARD_FIELDS,
            "limit": PAGE_SIZE,
            "page": page,
            "sort": "Sub-Award Amount" if subawards else "Award Amount",
            "order": "desc",
        }
        self.requests += 1
        try:
            res = await self._http.post(USASPENDING_URL, json=body)
        except httpx.HTTPError as exc:
            raise SourceError(f"{type(exc).__name__} on {USASPENDING_PATH} ({level} page {page})") from None
        if res.status_code != 200:
            raise SourceError(f"HTTP {res.status_code} on {USASPENDING_PATH} ({level} page {page})")
        try:
            data = res.json()
        except ValueError:
            raise SourceError(f"not JSON from {USASPENDING_PATH} ({level} page {page})") from None
        rows = [r for r in data.get("results") or [] if isinstance(r, dict)]
        return rows, bool((data.get("page_metadata") or {}).get("hasNext"))


# ---- recipients ------------------------------------------------------------

_LEGAL = {"inc", "incorporated", "llc", "corp", "corporation", "co", "ltd", "the", "pc", "pa"}
# Who isn't a provider a family would visit: state agencies (the prime
# recipient of nearly every formula grant) are kept but never suggested.
_STATE = re.compile(
    r"\b(STATE OF NEW JERSEY|NEW JERSEY (STATE )?(DEPT|DEPARTMENT)|(DEPT|DEPARTMENT) OF .*NEW JERSEY|"
    r", NEW JERSEY (DEPT|DEPARTMENT) OF|NJ (DEPT|DEPARTMENT)|TREASURY, NEW JERSEY|"
    r"NEW JERSEY HOUSING AND MORTGAGE FINANCE|NEW JERSEY ECONOMIC DEVELOPMENT AUTHORITY)\b"
)
# Counties, towns, housing authorities and school districts: real places
# families deal with, but a reviewer looks at them separately. Only a name
# that *is* the government counts: "Tri-County Community Action" and "Ocean
# County YMCA" are organizations.
_PLACE = r"(COUNTY|CITY|TOWNSHIP|TOWN|BOROUGH|VILLAGE)"
_GOVERNMENT = re.compile(
    rf"^{_PLACE} OF\b|, {_PLACE} OF\b|\b(COUNTY|TOWNSHIP|BOROUGH)$|"
    r"\bCOUNTY (BOARD|DEPARTMENT|DEPT|DIVISION|OFFICE|COMMISSIONERS)\b|"
    r"\b(HOUSING AUTHORITY|BOARD OF EDUCATION|SCHOOL DISTRICT|PUBLIC SCHOOLS|BOARD OF SOCIAL SERVICES|WELFARE BOARD)\b"
)
_STREET_WORDS = {"n", "s", "e", "w", "north", "south", "east", "west"}


def name_key(name: str | None) -> str:
    """The same normalization as `ResourceOrganization.name_key`."""
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def match_key(name: str | None) -> str:
    """`name_key` without legal suffixes: "TRI-COUNTY COMMUNITY ACTION
    AGENCY, INC." and "Tri-County Community Action Agency" agree."""
    return " ".join(w for w in name_key(name).split() if w not in _LEGAL)


def address_key(street: str | None, postal_code: str | None) -> str | None:
    """House number + first street word + ZIP 5: "110 COHANSEY ST",
    08302 and "110 Cohansey Street", "08302-1922" agree."""
    words = name_key(street).split()
    zip5 = re.sub(r"\D", "", postal_code or "")[:5]
    if len(words) < 2 or not words[0].isdigit() or len(zip5) != 5:
        return None
    rest = [w for w in words[1:] if w not in _STREET_WORDS] or words[1:]
    return f"{words[0]} {rest[0]} {zip5}"


def recipient_kind(name: str) -> str:
    upper = re.sub(r"\s+", " ", (name or "").upper()).strip(" .")
    if _STATE.search(upper):
        return "state"
    if _GOVERNMENT.search(upper):
        return "government"
    return "organization"


def _county(location: dict) -> str | None:
    name = _clean(location.get("county_name"))
    return name.title() if name else None


def _address(location: dict) -> dict[str, str | None]:
    zip5 = _clean(location.get("zip5"))
    return {
        "street": _clean(location.get("address_line1")),
        "city": (_clean(location.get("city_name")) or "").title() or None,
        "state": _clean(location.get("state_code")),
        "postal_code": zip5,
    }


def _amount(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def recipients(awards: list[dict], subawards: list[dict]) -> list[dict[str, Any]]:
    """Grants and subgrants folded into one row per recipient x ALN. A
    recipient is its UEI when it has one, else its name. Money passed on
    by a prime (the state, usually) is "sub"; both kinds is "both"."""
    out: dict[tuple[str, str], dict[str, Any]] = {}

    def add(*, aln: str | None, name: str | None, uei: str | None, location: dict, amount: Any, start: str | None, end: str | None, kind: str, award_id: str | None, via: str | None) -> None:
        name = _clean(name)
        aln = _clean(aln)
        if not name or not aln or aln not in FAMILY_ALNS or name.upper().startswith(("MULTIPLE RECIPIENTS", "REDACTED")):
            return
        key = (f"uei:{uei.upper()}" if uei else f"name:{match_key(name)}", aln)
        row = out.get(key)
        if row is None:
            row = out[key] = {
                "recipient_key": key[0],
                "recipient_uei": uei.upper() if uei else None,
                "name": name,
                "aln": aln,
                "address": _address(location),
                "county": _county(location),
                "amount": 0.0,
                "period_start": start,
                "period_end": end,
                "kinds": set(),
                "awards": [],
                "via": set(),
            }
        row["amount"] += _amount(amount)
        row["kinds"].add(kind)
        if start and (not row["period_start"] or start < row["period_start"]):
            row["period_start"] = start
        if end and (not row["period_end"] or end > row["period_end"]):
            row["period_end"] = end
        if award_id and award_id not in row["awards"] and len(row["awards"]) < MAX_AWARDS_KEPT:
            row["awards"].append(award_id)
        if via:
            row["via"].add(via)

    for a in awards:
        add(
            aln=a.get("CFDA Number"), name=a.get("Recipient Name"), uei=_clean(a.get("Recipient UEI")),
            location=a.get("Recipient Location") or {}, amount=a.get("Award Amount"),
            start=_clean(a.get("Start Date")), end=_clean(a.get("End Date")), kind="prime",
            award_id=_clean(a.get("Award ID")), via=None,
        )
    for s in subawards:
        listing = s.get("Assistance Listing") or {}
        when = _clean(s.get("Sub-Award Date"))
        add(
            aln=listing.get("cfda_number") if isinstance(listing, dict) else None, name=s.get("Sub-Awardee Name"),
            uei=_clean(s.get("Sub-Recipient UEI")), location=s.get("Sub-Recipient Location") or {},
            amount=s.get("Sub-Award Amount"), start=when, end=when, kind="sub",
            award_id=_clean(s.get("Sub-Award ID")), via=_clean(s.get("Prime Recipient Name")),
        )

    rows = []
    for row in out.values():
        kinds = row.pop("kinds")
        row["prime_or_sub"] = "both" if len(kinds) > 1 else next(iter(kinds))
        row["via"] = sorted(row["via"])
        row["amount"] = round(row["amount"], 2)
        row["kind"] = recipient_kind(row["name"])
        row["content_hash"] = _digest({k: v for k, v in row.items() if k != "content_hash"})
        rows.append(row)
    return rows


# ---- the refresh: writes federal_programs and federal_recipients only --------


async def _refresh_programs(db: AsyncSession, sam: Any, alns: list[str], now: datetime, summary: dict) -> None:
    """One SAM request per ALN. A listing SAM no longer has goes inactive;
    an unchanged one (same hash) is only marked seen. KeyRejected and
    RateLimited stop the loop and leave every stored program as it was."""
    existing = {p.aln: p for p in (await db.execute(select(FederalProgram).where(FederalProgram.aln.in_(alns)))).scalars()}
    for aln in alns:
        try:
            listing = await sam.listing(aln)
        except SourceError as exc:
            summary["errors"].append(str(exc)[:300])
            continue
        row = existing.get(aln)
        if listing is None:
            summary["programs_missing"].append(aln)
            if row is not None:
                row.status = "inactive"
            continue
        summary["programs"] += 1
        if row is None:
            row = FederalProgram(aln=aln)
            db.add(row)
            existing[aln] = row
            summary["programs_new"] += 1
        row.last_seen_at = now
        digest = listing_hash(listing)
        fields = program_fields(listing)
        if fields["status"] == "inactive":
            summary["programs_inactive"].append(aln)
        if row.content_hash == digest:
            continue
        if row.content_hash:
            summary["programs_changed"] += 1
        fields.pop("published_at", None)
        for attr, value in fields.items():
            setattr(row, attr, value)
        row.raw = listing
        row.content_hash = digest
        row.fetched_at = now
    await db.commit()


class _OrgMatcher:
    """Localz organizations by name (their own, or a service's
    organization name) and by street address, for matching recipients."""

    def __init__(self) -> None:
        self.by_name: dict[str, str] = {}
        self.by_address: dict[str, str] = {}

    @classmethod
    async def load(cls, db: AsyncSession) -> _OrgMatcher:
        m = cls()
        for org_id, name in (await db.execute(select(ResourceOrganization.id, ResourceOrganization.name))).all():
            if key := match_key(name):
                m.by_name.setdefault(key, str(org_id))
        rows = await db.execute(
            select(ResourceService.organization_id, ResourceService.organization_name, ResourceService.address, ResourceService.postal_code).where(
                ResourceService.organization_id.is_not(None)
            )
        )
        for org_id, org_name, street, postal in rows.all():
            if org_id is None:
                continue
            if key := match_key(org_name):
                m.by_name.setdefault(key, org_id)
            if key := address_key(street, postal):
                m.by_address.setdefault(key, org_id)
        return m

    def match(self, name: str, address: dict | None) -> tuple[str | None, str | None]:
        if org_id := self.by_name.get(match_key(name)):
            return org_id, "name"
        address = address or {}
        if (key := address_key(address.get("street"), address.get("postal_code"))) and (org_id := self.by_address.get(key)):
            return org_id, "address"
        return None, None


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


async def _refresh_recipients(db: AsyncSession, usa: Any, alns: list[str], window_days: int, now: datetime, summary: dict) -> None:
    """Every NJ grant and subgrant under `alns` in the window, folded into
    one row per recipient x ALN. Rows are never deleted (a recipient whose
    grant ended just stops being seen), and a run that couldn't read both
    kinds completely writes nothing, so a partial read can't shrink the
    amounts."""
    end = now.date()
    start = end - timedelta(days=window_days)
    fetched: dict[str, list[dict]] = {}
    for level in ("awards", "subawards"):
        rows: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            try:
                batch, more = await usa.page(level, alns, start, end, page)
            except SourceError as exc:
                summary["errors"].append(str(exc)[:300])
                return
            rows.extend(batch)
            if not more:
                break
        else:
            summary["errors"].append(f"{level}: stopped after {MAX_PAGES} pages")
            return
        fetched[level] = rows
        summary[level] = len(rows)
        await progress.checkpoint(summary)

    grouped = recipients(fetched["awards"], fetched["subawards"])
    matcher = await _OrgMatcher.load(db)
    existing = {(r.recipient_key, r.aln): r for r in (await db.execute(select(FederalRecipient))).scalars()}
    # A reviewer's decision is about the recipient, so a program row that
    # appears later starts with it.
    decided = {r.recipient_key: r for r in existing.values() if r.review_status != "open"}
    for g in grouped:
        row = existing.get((g["recipient_key"], g["aln"]))
        if row is None:
            row = FederalRecipient(recipient_key=g["recipient_key"], aln=g["aln"], first_seen_at=now)
            if (prior := decided.get(g["recipient_key"])) is not None:
                row.review_status, row.reviewed_by_user_id, row.reviewed_at = prior.review_status, prior.reviewed_by_user_id, prior.reviewed_at
            db.add(row)
            existing[(g["recipient_key"], g["aln"])] = row
            summary["new_rows"] += 1
        row.last_seen_at = now
        if row.content_hash != g["content_hash"]:
            row.recipient_uei = g["recipient_uei"]
            row.name = g["name"]
            row.address = g["address"]
            row.county = g["county"]
            row.amount = Decimal(str(g["amount"]))
            row.period_start = _day(g["period_start"])
            row.period_end = _day(g["period_end"])
            row.prime_or_sub = g["prime_or_sub"]
            row.kind = g["kind"]
            row.raw = {"awards": g["awards"], "via": g["via"]}
            row.content_hash = g["content_hash"]
        # Every run: Localz's organizations change between runs. A state
        # agency is never suggested, so it needs no match.
        row.organization_id, row.match_reason = (None, None) if row.kind == "state" else matcher.match(row.name, row.address)
    await db.commit()

    by_recipient: dict[str, FederalRecipient] = {}
    for g in grouped:
        by_recipient.setdefault(g["recipient_key"], existing[(g["recipient_key"], g["aln"])])
    summary["recipients"] = len(by_recipient)
    summary["matched"] = sum(1 for r in by_recipient.values() if r.organization_id)
    summary["suggested"] = sum(
        1 for r in by_recipient.values() if not r.organization_id and r.kind == "organization" and r.review_status == "open"
    )


def _now() -> datetime:
    return datetime.now(UTC)


async def refresh_federal(db: AsyncSession, cfg: dict, sam: Any = None, usa: Any = None) -> dict:
    """Step 1, programs from SAM.gov (needs SAM_GOV_API_KEY); step 2, NJ
    recipients from USAspending (no key). A missing or refused key stops
    step 1 only. `sam`/`usa` are for tests."""
    alns = sorted(cfg.get("alns") or FAMILY_ALNS)
    window_days = int(cfg.get("window_days") or RECIPIENT_WINDOW_DAYS)
    summary: dict[str, Any] = {
        "key": "ok",
        "programs": 0,
        "programs_new": 0,
        "programs_changed": 0,
        "programs_missing": [],
        "programs_inactive": [],
        "awards": 0,
        "subawards": 0,
        "recipients": 0,
        "new_rows": 0,
        "matched": 0,
        "suggested": 0,
        "errors": [],
    }
    now = _now()
    owns_sam = sam is None
    try:
        if owns_sam:
            sam = SamClient(os.getenv("SAM_GOV_API_KEY"))
            await sam.__aenter__()
        await _refresh_programs(db, sam, alns, now, summary)
    except KeyMissing:
        summary["key"] = "missing"
    except KeyRejected:
        await db.rollback()
        summary["key"] = "rejected"
        logger.warning("federal_sam_key_rejected")
    except RateLimited:
        await db.commit()
        summary["key"] = "rate_limited"
        logger.warning("federal_sam_rate_limited")
    finally:
        summary["sam_requests"] = getattr(sam, "requests", None)
        if owns_sam and sam is not None:
            await sam.__aexit__(None, None, None)
    await progress.checkpoint(summary)

    owns_usa = usa is None
    if owns_usa:
        usa = UsaspendingClient()
        await usa.__aenter__()
    try:
        await _refresh_recipients(db, usa, recipient_alns(alns), window_days, now, summary)
    finally:
        summary["usaspending_requests"] = getattr(usa, "requests", None)
        if owns_usa:
            await usa.__aexit__(None, None, None)
    summary["errors"] = summary["errors"][:10]
    return summary
