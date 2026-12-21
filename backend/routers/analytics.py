import re
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_permission
from database import get_db
from models import CommunitySubmission, PageVisit, School, StateDistrict, SurveyResponse, User
from resources.categories import CATEGORIES as LOCALZ_CATEGORIES

router = APIRouter(prefix="/page-views", tags=["analytics"])

_SCHOOL_TZ = ZoneInfo("America/New_York")

# Only the public pages worth measuring. An allowlist rather than "record
# whatever the client sends" keeps the table bounded and stops it being
# turned into a scratchpad by anyone who finds the endpoint.
_TRACKED_PATHS = {
    "/", "/chcomms", "/survey", "/schools", "/calendar", "/lunch", "/contact", "/start", "/privacy", "/local", "/directory",
    "/budgets",
}
# A school's own page is counted per school, but only for a school that
# exists: the slug is looked up and the row keyed on it, so the table stays
# bounded by the number of tracked schools whatever a client sends.
_SCHOOL_PAGE_RE = re.compile(r"^/schools/([^/]{1,100})$")
# A district's budget page the same way, against the state districts that
# have one (every NJ district, tracked by schoolz or not).
_BUDGET_PAGE_RE = re.compile(r"^/budgets/([^/]{1,100})$")
# Localz is counted here because it never loads GA (docs/LOCALZ_DESIGN.md):
# its home, its category pages, the provider landing page, and every listing
# as one row. Which listing someone opened is never recorded - the privacy
# page promises that - so /localz/r/<id> always lands on /localz/r/:id.
# Summer camp listings are one row of their own, /localz/r/:camp, which the
# listing page sends in place of /localz/r/:id once it knows the listing is a
# camp: a kind of listing, never which one. The browser names the row the same
# way (frontend/src/lib/visits.ts); a path missing from this list would match
# the listing pattern below and be counted as any other listing.
CAMP_LISTING_PATH = "/localz/r/:camp"
_LOCALZ_PATHS = {"/localz", "/localz/providers", "/localz/camps", CAMP_LISTING_PATH} | {
    f"/localz/{key}" for key in LOCALZ_CATEGORIES
}
_LOCALZ_LISTING_RE = re.compile(r"^/localz/r/[^/]{1,100}$")


async def _tracked_path(path: str, db: AsyncSession) -> str | None:
    if path == "/localz/":  # where the localz.sitenaut.com redirect lands
        path = "/localz"
    if path in _TRACKED_PATHS or path in _LOCALZ_PATHS:
        return path
    if _LOCALZ_LISTING_RE.match(path):
        return "/localz/r/:id"
    match = _BUDGET_PAGE_RE.match(path)
    if match:
        slug = (
            await db.execute(select(StateDistrict.slug).where(StateDistrict.slug == match.group(1)))
        ).scalar_one_or_none()
        return f"/budgets/{slug}" if slug else None
    match = _SCHOOL_PAGE_RE.match(path)
    if not match:
        return None
    key = match.group(1)
    slug = (
        await db.execute(select(School.slug).where(or_(School.slug == key, School.id == key)))
    ).scalar_one_or_none()
    return f"/schools/{slug}" if slug else None

_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,39}$")

# A crawler or automated browser is counted under its own label rather than
# dropped, so the visit report can say how many there were instead of
# leaving them to be guessed at inside "direct". It is not a visit by a
# person, so every visit total below leaves it out.
CRAWLER_SOURCE = "crawler"


def _today() -> str:
    return datetime.now(_SCHOOL_TZ).strftime("%Y-%m-%d")


def _clean_source(raw: str | None) -> str:
    """Normalized server-side rather than trusted: the client picks the
    label, but an arbitrary string would let anyone widen this column into
    free-form storage."""
    value = (raw or "").strip().lower()[:40]
    if not value or not _SOURCE_RE.match(value):
        return "other"
    return value


class PageViewIn(BaseModel):
    path: str = Field(max_length=100)
    source: str | None = Field(default=None, max_length=40)


@router.post("", status_code=status.HTTP_204_NO_CONTENT)
async def record_page_view(payload: PageViewIn, db: AsyncSession = Depends(get_db)) -> Response:
    """Public, unauthenticated, and intentionally boring: it increments one
    counter and returns nothing. Nothing identifying is accepted or stored -
    see the PageVisit model docstring."""
    path = await _tracked_path(payload.path, db)
    if path is None:
        # Not an error worth surfacing to a browser beacon - just ignore it.
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    day = _today()
    source = _clean_source(payload.source)
    statement = (
        pg_insert(PageVisit)
        .values(id=str(uuid.uuid4()), day=day, path=path, source=source, count=1)
        .on_conflict_do_update(
            constraint="uq_page_visits_day_path_source",
            set_={"count": PageVisit.__table__.c.count + 1, "updated_at": datetime.now(_SCHOOL_TZ)},
        )
    )
    await db.execute(statement)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class PageVisitRow(BaseModel):
    day: str
    path: str
    source: str
    count: int


class PageVisitReport(BaseModel):
    rows: list[PageVisitRow]
    totals_by_path: dict[str, int]
    totals_by_source: dict[str, int]


@router.get("", response_model=PageVisitReport)
async def read_page_views(
    days: int = 30, _: User = Depends(require_permission("analytics.view")), db: AsyncSession = Depends(get_db)
) -> PageVisitReport:
    since = (datetime.now(_SCHOOL_TZ) - timedelta(days=max(1, min(days, 365)))).strftime("%Y-%m-%d")
    result = await db.execute(
        select(PageVisit).where(PageVisit.day >= since).order_by(PageVisit.day.desc(), PageVisit.count.desc())
    )
    rows = result.scalars().all()

    totals_by_path: dict[str, int] = {}
    totals_by_source: dict[str, int] = {}
    for row in rows:
        totals_by_source[row.source] = totals_by_source.get(row.source, 0) + row.count
        if row.source != CRAWLER_SOURCE:
            totals_by_path[row.path] = totals_by_path.get(row.path, 0) + row.count

    return PageVisitReport(
        rows=[PageVisitRow(day=r.day, path=r.path, source=r.source, count=r.count) for r in rows],
        totals_by_path=dict(sorted(totals_by_path.items(), key=lambda kv: -kv[1])),
        totals_by_source=dict(sorted(totals_by_source.items(), key=lambda kv: -kv[1])),
    )


class DayVisits(BaseModel):
    day: str
    visits: int


class CampaignReport(BaseModel):
    """The shape of the report that's actually useful to look at, as
    opposed to PageVisitReport above (the raw day/path/source rows) - built
    because this exact set of numbers kept getting hand-queried by SQL
    every time someone asked "how's the campaign doing" and deserved a
    real page instead."""

    total_visits: int
    visits_today: int
    visits_yesterday: int
    by_source: dict[str, int]
    chcomms_reads: int
    survey_opened: int
    survey_completed: int
    start_page_visits: int
    newsletters_submitted: int
    newsletters_pending: int
    by_day: list[DayVisits]


_VISITS = PageVisit.source != CRAWLER_SOURCE


async def _path_total(db: AsyncSession, path: str) -> int:
    result = await db.execute(
        select(func.coalesce(func.sum(PageVisit.count), 0)).where(PageVisit.path == path, _VISITS)
    )
    return result.scalar_one()


@router.get("/campaign-report", response_model=CampaignReport)
async def campaign_report(_: User = Depends(require_permission("analytics.view")), db: AsyncSession = Depends(get_db)) -> CampaignReport:
    today = _today()
    yesterday = (datetime.now(_SCHOOL_TZ) - timedelta(days=1)).strftime("%Y-%m-%d")

    total_visits = (
        await db.execute(select(func.coalesce(func.sum(PageVisit.count), 0)).where(_VISITS))
    ).scalar_one()

    by_day_rows = (
        await db.execute(
            select(PageVisit.day, func.sum(PageVisit.count))
            .where(_VISITS)
            .group_by(PageVisit.day)
            .order_by(PageVisit.day)
        )
    ).all()
    by_day = {day: int(visits) for day, visits in by_day_rows}

    by_source_rows = (
        await db.execute(
            select(PageVisit.source, func.sum(PageVisit.count)).where(_VISITS).group_by(PageVisit.source)
        )
    ).all()
    by_source = dict(sorted(((source, int(visits)) for source, visits in by_source_rows), key=lambda kv: -kv[1]))

    survey_completed = (await db.execute(select(func.count()).select_from(SurveyResponse))).scalar_one()
    newsletters_submitted = (await db.execute(select(func.count()).select_from(CommunitySubmission))).scalar_one()
    newsletters_pending = (
        await db.execute(
            select(func.count()).select_from(CommunitySubmission).where(CommunitySubmission.status == "pending")
        )
    ).scalar_one()

    return CampaignReport(
        total_visits=int(total_visits),
        visits_today=by_day.get(today, 0),
        visits_yesterday=by_day.get(yesterday, 0),
        by_source=by_source,
        chcomms_reads=await _path_total(db, "/chcomms"),
        survey_opened=await _path_total(db, "/survey"),
        survey_completed=survey_completed,
        start_page_visits=await _path_total(db, "/start"),
        newsletters_submitted=newsletters_submitted,
        newsletters_pending=newsletters_pending,
        by_day=[DayVisits(day=day, visits=visits) for day, visits in sorted(by_day.items())],
    )
