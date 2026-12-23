from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import TypeAdapter
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user, get_optional_user, require_permission, sees_scan_internals
from database import get_db
from models import (
    District,
    DistrictTransportation,
    GuardianStudentLink,
    LunchMenuItem,
    SaccProgram,
    ScheduledJob,
    School,
    SchoolContentItem,
    SchoolDocument,
    SmoreBlock,
    SmoreNewsletter,
    StaffMember,
    StateDistrict,
    Student,
    User,
    derive_school_short_name,
)
from routers.smore_newsletters import _to_outs as _newsletters_to_outs
from routers.smore_newsletters import target_id
from scheduler.cron import public_scan_cron, spread_daily_cron
from scheduler.job_names import school_job_name
from schemas import (
    DistrictTransportationOut,
    LunchMenuItemOut,
    LunchMenuOut,
    SaccProgramOut,
    SchoolBudgetOut,
    SchoolContentItemOut,
    SchoolCreate,
    SchoolDocumentOut,
    SchoolDocumentUpdate,
    SchoolLateBusOut,
    SchoolOut,
    SchoolTodayOut,
    SchoolTransportationOut,
    SchoolUpdate,
    SmoreNewsletterOut,
    StaffMemberOut,
)
from services import gobound, public_lists
from services.arbiter import ATHLETICS_SOURCES, entity_id_from_athletics_url
from services.class_years import CLASS_PAGE_SOURCES
from services.content_translation import localize_outs
from services.digitalsports import host_from_athletics_url
from services.district_budget import DISTRICT_SCHOOL_TYPES, latest_budget
from services.i18n import fold, folded, request_lang
from services.school_slug import unique_school_slug
from services.school_today import build_today, resolve_lunch_menu
from services.transportation import has_answers, late_bus_for_school

router = APIRouter(prefix="/schools", tags=["schools"])

# All of these scan public sources (a school's own site, not Smore) - kept
# fresh on a 12h cadence rather than the weekly/monthly cadence that was
# here originally.


async def _ensure_staff_roster_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring staff-roster scan the first time a school
    gets a website_url - mirrors the SmoreNewsletter/District pattern."""
    if school.staff_roster_job_id or not school.website_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="staff_roster.scan",
        name=await school_job_name(db, "Staff roster scan", school),
        cron_expr=public_scan_cron("staff_roster.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.staff_roster_job_id = job.id


async def _ensure_documents_scan_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring documents scan (handbook discovery) the
    first time a school gets a website_url - runs even for schools whose
    handbook only ever surfaces via Smore, since the job also checks that."""
    if school.documents_scan_job_id or not school.website_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="documents.scan",
        name=await school_job_name(db, "Documents scan", school),
        cron_expr=public_scan_cron("documents.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.documents_scan_job_id = job.id


async def _ensure_school_info_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring school-info scan (address/main_phone from
    the school's own site) the first time a school gets a website_url."""
    if school.school_info_job_id or not school.website_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="school_info.scan",
        name=await school_job_name(db, "School info scan", school),
        cron_expr=public_scan_cron("school_info.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.school_info_job_id = job.id


async def _ensure_special_events_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring special-events-calendar scan the first
    time a school gets a special_events_calendar_url - unlike
    website_url-triggered scans, this is opt-in per school (most schools
    have no such page at all; set by hand once confirmed real, as with
    Chesterbrook Academy)."""
    if school.special_events_scan_job_id or not school.special_events_calendar_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="special_events.scan",
        name=await school_job_name(db, "Special events scan", school),
        cron_expr="0 8 * * 1",
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.special_events_scan_job_id = job.id


async def _ensure_activities_calendar_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring scan of a HIGH SCHOOL's own activities
    calendar (.ics) the first time it gets activities_calendar_ics_url -
    opt-in, like special_events_calendar_url, since most schools have no
    such feed at all. See docs/HS_CLASS_PAGES_DESIGN.md."""
    if school.activities_calendar_job_id or not school.activities_calendar_ics_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="hs_class_calendar.scan",
        name=await school_job_name(db, "HS activities calendar scan", school),
        cron_expr=public_scan_cron("hs_class_calendar.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.activities_calendar_job_id = job.id


async def _ensure_athletics_calendar_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring games-calendar scan the first time
    athletics_url is a real ArbiterLive /m/team/<id> page, a
    <school>.digitalsports.com site or a GoBound calendar subscription link -
    most schools' link is just a plain outbound site link with nothing to
    scan, so this checks the URL shape rather than firing on athletics_url alone."""
    url = school.athletics_url
    if school.athletics_calendar_job_id or not (entity_id_from_athletics_url(url) or host_from_athletics_url(url) or gobound.feed_url(url)):
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="athletics_calendar.scan",
        name=await school_job_name(db, "Athletics calendar scan", school),
        cron_expr=(spread_daily_cron if host_from_athletics_url(url) else public_scan_cron)("athletics_calendar.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.athletics_calendar_job_id = job.id


async def _ensure_givebacks_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring Givebacks PTA-site scan the first time
    givebacks_shortname is set - same opt-in pattern as
    _ensure_athletics_calendar_job, but there's no URL-shape check to make
    here: a shortname is either set to a verified org or it isn't (see
    services/givebacks.py:verified_match, used at onboarding time, not
    every scan)."""
    if school.givebacks_job_id or not school.givebacks_shortname:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="givebacks.scan",
        name=await school_job_name(db, "Givebacks PTA scan", school),
        cron_expr=public_scan_cron("givebacks.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.givebacks_job_id = job.id


async def _ensure_fdmealplanner_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring FD MealPlanner menu scan the first time a
    school gets fdmealplanner_location."""
    if school.fdmealplanner_job_id or not school.fdmealplanner_location:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="fdmealplanner_menu.scan",
        name=await school_job_name(db, "FD MealPlanner menu scan", school),
        cron_expr=public_scan_cron("fdmealplanner_menu.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.fdmealplanner_job_id = job.id


async def _ensure_presence_menu_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring Presence menu scan the first time a school
    gets presence_menu_page_url."""
    if school.presence_menu_job_id or not school.presence_menu_page_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="presence_menu.scan",
        name=await school_job_name(db, "Presence menu scan", school),
        cron_expr=public_scan_cron("presence_menu.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.presence_menu_job_id = job.id


async def _ensure_healthepro_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring Health-e Pro menu scan the first time a
    school gets healthepro_location."""
    if school.healthepro_job_id or not school.healthepro_location:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="healthepro_menu.scan",
        name=await school_job_name(db, "Health-e Pro menu scan", school),
        cron_expr=public_scan_cron("healthepro_menu.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.healthepro_job_id = job.id


async def _ensure_myschoolplate_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring MySchoolPlate menu scan the first time a
    school gets myschoolplate_location."""
    if school.myschoolplate_job_id or not school.myschoolplate_location:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="myschoolplate_menu.scan",
        name=await school_job_name(db, "MySchoolPlate menu scan", school),
        cron_expr=public_scan_cron("myschoolplate_menu.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.myschoolplate_job_id = job.id


async def _ensure_nutrislice_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring Nutrislice menu scan the first time a
    school gets nutrislice_location."""
    if school.nutrislice_job_id or not school.nutrislice_location:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="nutrislice_menu.scan",
        name=await school_job_name(db, "Nutrislice menu scan", school),
        cron_expr=public_scan_cron("nutrislice_menu.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.nutrislice_job_id = job.id


async def _ensure_announcements_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring scan of a HIGH SCHOOL's Morning
    Announcements doc the first time it gets announcements_doc_url. Tighter
    cadence than the other HS scans, set on the job kind itself
    (scheduler/jobs/hs_announcements_scan.py) - this source's value is
    same-day content a 12h cadence would routinely miss."""
    if school.announcements_job_id or not school.announcements_doc_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="hs_announcements.scan",
        name=await school_job_name(db, "HS announcements scan", school),
        cron_expr="0 6-18/2 * * 1-5",
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.announcements_job_id = job.id


async def _ensure_activities_site_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring crawl of a HIGH SCHOOL's own activities
    microsite the first time it gets activities_site_url."""
    if school.activities_site_job_id or not school.activities_site_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="hs_activities_site.scan",
        name=await school_job_name(db, "HS activities site scan", school),
        cron_expr=public_scan_cron("hs_activities_site.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.activities_site_job_id = job.id


async def _ensure_events_doc_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring parse of a school's own events-calendar
    Google Doc the first time it gets events_doc_url."""
    if school.events_doc_job_id or not school.events_doc_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="school_events_doc.scan",
        name=await school_job_name(db, "School events doc scan", school),
        cron_expr=public_scan_cron("school_events_doc.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.events_doc_job_id = job.id


async def _ensure_bulletin_job(db: AsyncSession, school: School, user: User) -> None:
    """Auto-creates the recurring read of a school's weekly student bulletin
    Google Doc the first time it gets bulletin_doc_url."""
    if school.bulletin_doc_job_id or not school.bulletin_doc_url:
        return
    job = ScheduledJob(
        owner_user_id=user.id,
        kind="student_bulletin.scan",
        name=await school_job_name(db, "Student bulletin scan", school),
        cron_expr=public_scan_cron("student_bulletin.scan", school.id),
        params={"school_id": school.id},
        enabled=True,
    )
    db.add(job)
    await db.flush()
    school.bulletin_doc_job_id = job.id


async def resolve_school(school_id: str, db: AsyncSession = Depends(get_db)) -> School:
    """Path param is either a School.id (UUID) or its slug - lets a
    school's page be shared as a real URL (/schools/bret-harte-elementary)
    while every existing id-based link/API call keeps working unchanged."""
    result = await db.execute(select(School).where(or_(School.id == school_id, School.slug == school_id)))
    school = result.scalar_one_or_none()
    if not school:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "School not found")
    return school


async def _all_schools(db: AsyncSession) -> list[School]:
    return list((await db.execute(select(School).order_by(School.name))).scalars().all())


_SCHOOLS_ADAPTER = TypeAdapter(list[SchoolOut])


@router.get("", response_model=list[SchoolOut])
async def list_schools(request: Request, db: AsyncSession = Depends(get_db)):
    """Public - the whole shared school directory is meant to be
    browsable/bookmarkable without an account. Every page asks for it, so an
    anonymous visitor's copy is cached (services/public_lists.py)."""
    cached = await public_lists.cached_json(request, ("schools",), _all_schools, _SCHOOLS_ADAPTER)
    return cached if cached is not None else await _all_schools(db)


@router.get("/mine", response_model=list[SchoolOut])
async def list_my_schools(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Schools attended by any student on the current guardian's own
    profile - a filtered view over the same shared /schools data."""
    school_ids = (
        select(Student.school_id)
        .join(GuardianStudentLink, GuardianStudentLink.student_id == Student.id)
        .where(GuardianStudentLink.guardian_user_id == user.id, Student.school_id.is_not(None))
        .distinct()
    )
    result = await db.execute(select(School).where(School.id.in_(school_ids)).order_by(School.name))
    return result.scalars().all()


@router.post("", response_model=SchoolOut, status_code=status.HTTP_201_CREATED)
async def create_school(payload: SchoolCreate, user: User = Depends(require_permission("schools.manage")), db: AsyncSession = Depends(get_db)):
    district_id = await target_id(db, District, payload.district_id)
    district = await db.get(District, district_id) if district_id else None
    district_name = district.name if district else None

    short_name = payload.short_name or derive_school_short_name(payload.name, district_name)
    school = School(
        name=payload.name,
        slug=await unique_school_slug(db, short_name or payload.name),
        short_name=short_name,
        district_id=district_id,
        school_type=payload.school_type,
        address=payload.address,
        main_phone=payload.main_phone,
        website_url=payload.website_url,
        created_by_user_id=user.id,
    )
    db.add(school)
    await db.flush()
    await _ensure_staff_roster_job(db, school, user)
    await _ensure_documents_scan_job(db, school, user)
    await _ensure_school_info_job(db, school, user)
    await db.commit()
    await db.refresh(school)
    return school


@router.get("/{school_id}", response_model=SchoolOut)
async def get_school(school: School = Depends(resolve_school)):
    return school


@router.patch("/{school_id}", response_model=SchoolOut)
async def update_school(
    payload: SchoolUpdate, school: School = Depends(resolve_school), user: User = Depends(require_permission("schools.manage")), db: AsyncSession = Depends(get_db)
):
    if payload.short_name is not None:
        school.short_name = payload.short_name
    if payload.district_id is not None:
        school.district_id = await target_id(db, District, payload.district_id)
    if payload.school_type is not None:
        school.school_type = payload.school_type
    if payload.website_url is not None:
        school.website_url = payload.website_url
    if payload.logo_url is not None and (payload.logo_url or None) != school.logo_url:
        # A different image - the old backing says nothing about it.
        school.logo_backing = None
    for field in (
        "start_time", "end_time", "early_dismissal_time", "delayed_opening_time", "athletics_url", "logo_url", "logo_backing",
        "special_events_calendar_url", "activities_calendar_ics_url", "announcements_doc_url", "activities_site_url",
        "events_doc_url", "bulletin_doc_url", "apptegy_org_id", "givebacks_shortname", "fdmealplanner_location",
        "healthepro_location", "myschoolplate_location", "nutrislice_location", "presence_menu_page_url", "staff_directory_url",
    ):
        value = getattr(payload, field)
        if value is not None:
            setattr(school, field, value or None)
    if payload.arbiter_events_calendar is not None:
        school.arbiter_events_calendar = payload.arbiter_events_calendar
    if payload.arbiter_events_district_wide is not None:
        school.arbiter_events_district_wide = payload.arbiter_events_district_wide
    if payload.bell_periods is not None:
        # Plain dicts for the JSON column - payload.bell_periods is typed
        # BellPeriodEntry objects (so the request body gets validated),
        # not something the JSON column can store directly.
        school.bell_periods = {variant: [p.model_dump() for p in periods] for variant, periods in payload.bell_periods.items()}
    await _ensure_staff_roster_job(db, school, user)
    await _ensure_documents_scan_job(db, school, user)
    await _ensure_school_info_job(db, school, user)
    await _ensure_special_events_job(db, school, user)
    await _ensure_activities_calendar_job(db, school, user)
    await _ensure_announcements_job(db, school, user)
    await _ensure_activities_site_job(db, school, user)
    await _ensure_events_doc_job(db, school, user)
    await _ensure_bulletin_job(db, school, user)
    await _ensure_athletics_calendar_job(db, school, user)
    await _ensure_givebacks_job(db, school, user)
    await _ensure_fdmealplanner_job(db, school, user)
    await _ensure_healthepro_job(db, school, user)
    await _ensure_myschoolplate_job(db, school, user)
    await _ensure_nutrislice_job(db, school, user)
    await _ensure_presence_menu_job(db, school, user)
    await db.commit()
    await db.refresh(school)
    return school


@router.get("/{school_id}/staff", response_model=list[StaffMemberOut])
async def list_school_staff(school: School = Depends(resolve_school), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(StaffMember).where(StaffMember.school_id == school.id).order_by(StaffMember.full_name))
    return result.scalars().all()


@router.post("/{school_id}/staff/run-now")
async def run_staff_roster_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.staff_roster_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked staff-roster job")

    from scheduler.runner import run_job_now

    await run_job_now(school.staff_roster_job_id)
    return {"status": "started"}


@router.post("/{school_id}/info/run-now")
async def run_school_info_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.school_info_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked school-info job")

    from scheduler.runner import run_job_now

    await run_job_now(school.school_info_job_id)
    return {"status": "started"}


@router.get("/{school_id}/documents", response_model=list[SchoolDocumentOut])
async def list_school_documents(
    include_superseded: bool = False, school: School = Depends(resolve_school), db: AsyncSession = Depends(get_db)
):
    query = select(SchoolDocument).where(SchoolDocument.school_id == school.id)
    if not include_superseded:
        query = query.where(SchoolDocument.is_current.is_(True))
    query = query.order_by(SchoolDocument.doc_type, SchoolDocument.title)
    result = await db.execute(query)
    return result.scalars().all()


@router.patch("/{school_id}/documents/{document_id}", response_model=SchoolDocumentOut)
async def update_school_document(
    document_id: str,
    payload: SchoolDocumentUpdate,
    school: School = Depends(resolve_school),
    _: User = Depends(require_permission("schools.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Dismiss a file the documents scan got wrong (or undo it). A dismissed
    document is never current; undoing makes it current until the next
    scan settles which year wins."""
    doc = (
        await db.execute(select(SchoolDocument).where(SchoolDocument.id == document_id, SchoolDocument.school_id == school.id))
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    doc.dismissed_at = datetime.now(UTC) if payload.dismissed else None
    doc.is_current = not payload.dismissed
    await db.commit()
    await db.refresh(doc)
    return doc


@router.post("/{school_id}/documents/run-now")
async def run_documents_scan_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.documents_scan_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked documents-scan job")

    from scheduler.runner import run_job_now

    await run_job_now(school.documents_scan_job_id)
    return {"status": "started"}


@router.post("/{school_id}/special-events/run-now")
async def run_special_events_scan_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.special_events_scan_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked special-events-scan job")

    from scheduler.runner import run_job_now

    await run_job_now(school.special_events_scan_job_id)
    return {"status": "started"}


@router.post("/{school_id}/activities-calendar/run-now")
async def run_activities_calendar_scan_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.activities_calendar_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked activities-calendar job")

    from scheduler.runner import run_job_now

    await run_job_now(school.activities_calendar_job_id)
    return {"status": "started"}


@router.post("/{school_id}/announcements/run-now")
async def run_announcements_scan_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.announcements_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked announcements job")

    from scheduler.runner import run_job_now

    await run_job_now(school.announcements_job_id)
    return {"status": "started"}


@router.post("/{school_id}/events-doc/run-now")
async def run_events_doc_scan_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.events_doc_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked events-doc job")

    from scheduler.runner import run_job_now

    await run_job_now(school.events_doc_job_id)
    return {"status": "started"}


@router.post("/{school_id}/bulletin/run-now")
async def run_bulletin_scan_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.bulletin_doc_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked student-bulletin job")

    from scheduler.runner import run_job_now

    await run_job_now(school.bulletin_doc_job_id)
    return {"status": "started"}


@router.post("/{school_id}/activities-site/run-now")
async def run_activities_site_scan_now(school: School = Depends(resolve_school), _: User = Depends(require_permission("schools.manage"))):
    if not school.activities_site_job_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "School has no linked activities-site job")

    from scheduler.runner import run_job_now

    await run_job_now(school.activities_site_job_id)
    return {"status": "started"}


@router.get("/{school_id}/today", response_model=SchoolTodayOut)
async def get_school_today(
    school: School = Depends(resolve_school),
    user: User | None = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
    lang: str = Depends(request_lang),
    on: date | None = Query(None, description="Build the card for this local date instead of today (within two weeks either side)."),
):
    """Public. Everything one Today-feed card needs in a single request:
    day status (closed/early dismissal/open, from the district feed),
    hours, rotation day, today's + next lunch, SACC, role-based contacts,
    the next few dated items, this week's strip, and any closure/early
    dismissal alerts in the next 7 days."""
    if on is not None:
        local_today = datetime.now(ZoneInfo("America/New_York")).date()
        if abs((on - local_today).days) > 14:
            raise HTTPException(status_code=422, detail="`on` must be within two weeks of today")
    return await build_today(db, school, today=on, user_id=user.id if user else None, lang=lang)


@router.get("/{school_id}/transportation", response_model=SchoolTransportationOut | None)
async def get_school_transportation(school: School = Depends(resolve_school), db: AsyncSession = Depends(get_db)):
    """Public. The district's bus info plus this school's own late-bus
    contractor (null for elementary schools, which have no late bus).
    Null altogether for a school with no district, or whose district
    hasn't been scanned yet or gave the scan nothing a parent can act on."""
    if not school.district_id:
        return None
    row = (await db.execute(select(DistrictTransportation).where(DistrictTransportation.district_id == school.district_id))).scalar_one_or_none()
    if not row or not has_answers(row):
        return None
    late = late_bus_for_school(row.late_bus_contractors, school.name, school.short_name)
    return SchoolTransportationOut(
        district=DistrictTransportationOut.model_validate(row, from_attributes=True),
        late_bus=SchoolLateBusOut(**late) if late else None,
    )


@router.get("/{school_id}/budget", response_model=SchoolBudgetOut | None)
async def get_school_budget(school: School = Depends(resolve_school), db: AsyncSession = Depends(get_db)):
    """Public. The district's latest imported budget year (models.DistrictBudget):
    state figures with their source documents, plus the district's own words
    where we have them. Null for a school with no district, one that isn't the
    district's own K-12 school (a preschool, private ones among them, filed
    under the district for the town picker), or a district with no figures on
    file (a district not imported yet)."""
    if not school.district_id or school.school_type not in DISTRICT_SCHOOL_TYPES:
        return None
    budget = await latest_budget(db, school.district_id)
    district = await db.get(District, school.district_id)
    if not budget or not district:
        return None
    state_district = await db.get(StateDistrict, budget.state_district_id) if budget.state_district_id else None
    return SchoolBudgetOut(
        district_name=district.name,
        slug=state_district.slug if state_district else None,
        **{k: getattr(budget, k) for k in SchoolBudgetOut.model_fields if k not in ("district_name", "slug")},
    )


@router.get("/{school_id}/sacc", response_model=SaccProgramOut | None)
async def get_school_sacc(school: School = Depends(resolve_school), db: AsyncSession = Depends(get_db)):
    """Returns null for schools that don't host SACC - not every elementary
    school's family is enrolled, and middle/high schools/the district's
    Early Childhood Center don't have the program at all."""
    result = await db.execute(select(SaccProgram).where(SaccProgram.school_id == school.id))
    return result.scalar_one_or_none()


@router.get("/{school_id}/lunch-menu", response_model=LunchMenuOut | None)
async def get_school_lunch_menu(
    meal_type: str = "lunch",
    school: School = Depends(resolve_school),
    db: AsyncSession = Depends(get_db),
):
    """Looks up, in order: this school's own newsletter-embedded menu (a
    private preschool has no district PDF pipeline at all), then the
    shared district+school_type PDF-based menu - the parent never needs to
    know or visit the district's own menu page, or care which source it
    came from. Of each, the menu covering today, else the next one to
    start (see resolve_lunch_menu)."""
    menu = await resolve_lunch_menu(db, school, meal_type)
    if not menu:
        return None

    items = (
        (await db.execute(select(LunchMenuItem).where(LunchMenuItem.lunch_menu_id == menu.id).order_by(LunchMenuItem.menu_date)))
        .scalars()
        .all()
    )
    district = await db.get(District, menu.district_id) if menu.district_id else None
    return LunchMenuOut(
        id=menu.id,
        school_type=menu.school_type,
        meal_type=menu.meal_type,
        period_label=menu.period_label,
        source_pdf_url=menu.source_pdf_url,
        source_page_url=district.food_services_menu_url if district else None,
        parsed_at=menu.parsed_at,
        items=[LunchMenuItemOut.model_validate(i) for i in items],
    )


@router.get("/{school_id}/newsletters", response_model=list[SmoreNewsletterOut])
async def list_school_newsletters(
    request: Request,
    school: School = Depends(resolve_school),
    user: User | None = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    # Newest first, because the school page shows the first row as "the"
    # newsletter. "Newest" is when a row last gained content, not when it was
    # created or last scanned: a recurring job pinned to a stale issue URL is
    # re-scanned every week (fresh last_scanned_at) but never sees a new
    # block, so it must lose to a newer issue added as its own row.
    freshest = func.greatest(SmoreNewsletter.created_at, func.coalesce(func.max(SmoreBlock.first_seen_at), SmoreNewsletter.created_at))
    result = await db.execute(
        select(SmoreNewsletter)
        .outerjoin(SmoreBlock, SmoreBlock.newsletter_id == SmoreNewsletter.id)
        .where(SmoreNewsletter.school_id == school.id)
        .group_by(SmoreNewsletter.id)
        .order_by(freshest.desc(), SmoreNewsletter.created_at.desc())
    )
    internals = await sees_scan_internals(request, db, user, "newsletters.manage")
    return await _newsletters_to_outs(db, list(result.scalars().all()), internals=internals)


@router.get("/{school_id}/content", response_model=list[SchoolContentItemOut])
async def list_school_content(
    category: str | None = None,
    q: str | None = None,
    include_superseded: bool = False,
    include_class_sources: bool = False,
    include_past: bool = False,
    school: School = Depends(resolve_school),
    db: AsyncSession = Depends(get_db),
    lang: str = Depends(request_lang),
):
    """A school's own view includes both its school-scoped items and its
    district's district-scoped items (e.g. holiday closures) - a parent
    looking at their kid's school page shouldn't have to separately check
    a district page to see "school closed" days.

    include_class_sources=False (the default) excludes the high-school
    class-page sources (a school's own activities calendar/announcements,
    which run to dozens of club-meeting-level items a week) - exactly the
    "too much detail for a general view" case a per-class page
    (/schools/{id}/class-years/{grad_year}/content, which always includes
    them) exists to absorb instead. See docs/HS_CLASS_PAGES_DESIGN.md.

    include_past=False (the default) drops items that ended before
    yesterday. Calendar scans only ever add, so a big school's history ran to
    thousands of rows (~2 MB) on every page view and tripped the route-p95
    alert. Undated items (people, programs, reminders) always stay."""
    scope_filter = SchoolContentItem.school_id == school.id
    if school.district_id:
        scope_filter = or_(scope_filter, SchoolContentItem.district_id == school.district_id)
    query = select(SchoolContentItem).where(scope_filter)
    if not include_superseded:
        query = query.where(SchoolContentItem.is_current.is_(True))
    if not include_class_sources:
        query = query.where(SchoolContentItem.source.not_in(CLASS_PAGE_SOURCES))
    # Not yet surfaced anywhere - no toggle exists for this one yet, unlike
    # CLASS_PAGE_SOURCES (see services/arbiter.py). Unconditional until
    # that's decided, so the data can be captured now without dumping
    # dozens of games a week into every family's calendar meanwhile.
    query = query.where(SchoolContentItem.source.not_in(ATHLETICS_SOURCES))
    if not include_past:
        # A day of slack so a timezone edge never hides today's event.
        cutoff = datetime.now(UTC) - timedelta(days=1)
        query = query.where(
            or_(
                SchoolContentItem.start_date.is_(None),
                func.coalesce(SchoolContentItem.end_date, SchoolContentItem.start_date) >= cutoff,
            )
        )
    if category:
        query = query.where(SchoolContentItem.category == category)
    if q:
        like = f"%{fold(q)}%"
        query = query.where(or_(folded(SchoolContentItem.title).like(like), folded(SchoolContentItem.description).like(like)))
    query = query.order_by(SchoolContentItem.extracted_at.desc())
    items = (await db.execute(query)).scalars().all()
    # A district item restricted to specific school types (e.g. an
    # elementary-only rotation calendar) shouldn't show up on a middle/high
    # school's own page just because they share a district.
    items = [
        i
        for i in items
        if not i.applies_to_school_types or not school.school_type or school.school_type in i.applies_to_school_types
    ]
    if lang == "en":
        return items
    outs = [SchoolContentItemOut.model_validate(i, from_attributes=True) for i in items]
    return await localize_outs(db, items, outs, lang)
