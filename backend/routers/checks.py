"""Checks - questions a person answers by looking (models.Check).

Opening, approving, undoing and closing a check are a schools admin's
(`schools.manage`): they decide what gets asked and stand behind what is
saved. Seeing the queue is `checks.view`, answering is `checks.manage`. That
second permission is the whole point: someone who holds it and nothing else
can change exactly one field of one school per check, and only to a value
the app has tested (services/checks.py)."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_permission
from database import get_db
from models import Check, District, School, User
from routers.schools import _ensure_fdmealplanner_job
from services import checks

router = APIRouter(prefix="/admin/checks", tags=["checks"])

_UNANSWERED = ("open", "cant_find")
_LIVE = ("open", "waiting")


class CheckSchoolOut(BaseModel):
    id: str
    slug: str
    name: str
    website_url: str | None
    district_name: str | None
    district_website_url: str | None


class CheckOut(BaseModel):
    id: str
    kind: str
    kind_label: str
    question: str
    status: str
    note: str | None
    issue_url: str | None
    school: CheckSchoolOut | None
    answer: dict | None
    answer_note: str | None
    evidence: dict | None
    before: dict | None
    after: dict | None
    answered_by: str | None
    answered_at: datetime | None
    applied_at: datetime | None
    reverted_at: datetime | None
    created_at: datetime


class CheckIn(BaseModel):
    kind: str
    school: str = Field(description="A school's id or slug.")
    note: str | None = Field(default=None, max_length=2000)
    issue_url: str | None = Field(default=None, max_length=500, pattern=r"^https://")


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=1000)
    note: str | None = Field(default=None, max_length=2000)


class TestIn(BaseModel):
    answer: str = Field(min_length=1, max_length=1000)


class NoteIn(BaseModel):
    note: str = Field(min_length=3, max_length=2000)


async def _out(db: AsyncSession, rows: list[Check]) -> list[CheckOut]:
    school_ids = {c.school_id for c in rows if c.school_id}
    schools = {s.id: s for s in (await db.execute(select(School).where(School.id.in_(school_ids)))).scalars()} if school_ids else {}
    district_ids = {s.district_id for s in schools.values() if s.district_id}
    districts = {d.id: d for d in (await db.execute(select(District).where(District.id.in_(district_ids)))).scalars()} if district_ids else {}
    user_ids = {c.answered_by_user_id for c in rows if c.answered_by_user_id}
    names = dict((await db.execute(select(User.id, User.username).where(User.id.in_(user_ids)))).all()) if user_ids else {}
    out = []
    for c in rows:
        kind = checks.KINDS[c.kind]
        school = schools.get(c.school_id or "")
        district = districts.get(school.district_id or "") if school else None
        out.append(
            CheckOut(
                id=c.id, kind=c.kind, kind_label=kind.label, question=kind.question, status=c.status, note=c.note, issue_url=c.issue_url,
                school=CheckSchoolOut(
                    id=school.id, slug=school.slug, name=school.name, website_url=school.website_url,
                    district_name=district.name if district else None, district_website_url=district.website_url if district else None,
                ) if school else None,
                answer=c.answer, answer_note=c.answer_note, evidence=c.evidence, before=c.before, after=c.after,
                answered_by=names.get(c.answered_by_user_id or ""), answered_at=c.answered_at, applied_at=c.applied_at,
                reverted_at=c.reverted_at, created_at=c.created_at,
            )
        )
    return out


async def _one(db: AsyncSession, check: Check) -> CheckOut:
    await db.refresh(check)
    return (await _out(db, [check]))[0]


async def _check(check_id: str, db: AsyncSession = Depends(get_db)) -> Check:
    check = await db.get(Check, check_id)
    if check is None or check.kind not in checks.KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Check not found")
    return check


async def _target(db: AsyncSession, check: Check) -> tuple[School, District | None]:
    school = await db.get(School, check.school_id) if check.school_id else None
    if school is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This check's school is gone")
    return school, (await db.get(District, school.district_id) if school.district_id else None)


# Shown to the person as it is, when someone else got to a check first.
_NOW = {
    "open": "This check is waiting for an answer.",
    "waiting": "This check has an answer waiting for an admin to look at.",
    "applied": "This check has already been answered and saved.",
    "cant_find": "Someone has already marked this one as not found.",
    "closed": "This check has been closed.",
}


def _must_be(check: Check, *statuses: str) -> None:
    if check.status not in statuses:
        raise HTTPException(status.HTTP_409_CONFLICT, _NOW.get(check.status, "This check has changed."))


async def _apply(db: AsyncSession, check: Check, school: School, actor: User) -> str | None:
    """Write the answer to the school. Returns the id of a scan job that was
    already there and should be run again; a new job runs by itself."""
    field = checks.KINDS[check.kind].field
    value = (check.answer or {}).get("value")
    check.before = {field: getattr(school, field)}
    setattr(school, field, value)
    check.after = {field: value}
    check.status = "applied"
    check.applied_at = datetime.now(UTC)
    existing = school.fdmealplanner_job_id
    # The job belongs to whoever asked the question when they still have an
    # account: a helper's account may be removed later.
    owner = (await db.get(User, check.created_by_user_id) if check.created_by_user_id else None) or actor
    await _ensure_fdmealplanner_job(db, school, owner)
    return existing


async def _run_again(job_id: str | None) -> None:
    if job_id:
        from scheduler.runner import run_job_now

        await run_job_now(job_id)


@router.get("", response_model=list[CheckOut])
async def list_checks(
    status_in: str | None = None, db: AsyncSession = Depends(get_db), _: User = Depends(require_permission("checks.view"))
):
    """Waiting ones first, oldest first; then the rest, newest first.
    `status_in` narrows to a comma-separated list of statuses."""
    query = select(Check).where(Check.kind.in_(checks.KINDS))
    if status_in:
        query = query.where(Check.status.in_([s.strip() for s in status_in.split(",") if s.strip()]))
    live = case((Check.status.in_(_LIVE), 0), else_=1)
    rows = list((await db.execute(query.order_by(live, Check.created_at).limit(500))).scalars())
    done = sorted((c for c in rows if c.status not in _LIVE), key=lambda c: c.updated_at, reverse=True)
    return await _out(db, [c for c in rows if c.status in _LIVE] + done)


@router.post("", response_model=CheckOut, status_code=status.HTTP_201_CREATED)
async def open_check(payload: CheckIn, db: AsyncSession = Depends(get_db), user: User = Depends(require_permission("schools.manage"))):
    if payload.kind not in checks.KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown kind. Kinds: {', '.join(sorted(checks.KINDS))}")
    school = (await db.execute(select(School).where((School.id == payload.school) | (School.slug == payload.school)))).scalar_one_or_none()
    if school is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No school with that id or slug")
    same = await db.execute(select(Check.id).where(Check.kind == payload.kind, Check.school_id == school.id, Check.status.in_((*_LIVE, "cant_find"))))
    if same.first():
        raise HTTPException(status.HTTP_409_CONFLICT, "This school already has that check waiting")
    check = Check(kind=payload.kind, school_id=school.id, note=payload.note, issue_url=payload.issue_url, created_by_user_id=user.id)
    db.add(check)
    await db.commit()
    return await _one(db, check)


@router.post("/{check_id}/test")
async def test_answer(
    payload: TestIn, _: User = Depends(require_permission("checks.manage")), check: Check = Depends(_check), db: AsyncSession = Depends(get_db)
) -> dict:
    """What an answer leads to, shown to the person before they save it."""
    _must_be(check, *_UNANSWERED)
    school, district = await _target(db, check)
    return await checks.try_fd_menu(school, district, payload.answer)


@router.post("/{check_id}/answer", response_model=CheckOut)
async def answer_check(
    payload: AnswerIn, user: User = Depends(require_permission("checks.manage")), check: Check = Depends(_check), db: AsyncSession = Depends(get_db)
):
    """Tested again here, never trusted from the browser. A tested answer is
    saved to the school at once; one whose menu the site names for somewhere
    else waits for an admin."""
    _must_be(check, *_UNANSWERED)
    school, district = await _target(db, check)
    result = await checks.try_fd_menu(school, district, payload.answer)
    if not result["ok"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, result["problem"])
    check.answer = {"value": result["location"], "pasted": payload.answer.strip()}
    check.answer_note = (payload.note or "").strip() or None
    check.evidence = {k: result[k] for k in ("account_name", "menu_name", "grades", "calendar_url", "days", "names_agree")}
    check.answered_by_user_id = user.id
    check.answered_at = datetime.now(UTC)
    check.reverted_at = None
    rerun = None
    if result["names_agree"]:
        rerun = await _apply(db, check, school, user)
    else:
        check.status = "waiting"
    await db.commit()
    await _run_again(rerun)
    return await _one(db, check)


@router.post("/{check_id}/cant-find", response_model=CheckOut)
async def cant_find(
    payload: NoteIn, user: User = Depends(require_permission("checks.manage")), check: Check = Depends(_check), db: AsyncSession = Depends(get_db)
):
    """Looked and it isn't there. The note says where they looked."""
    _must_be(check, "open")
    check.status = "cant_find"
    check.answer = None
    check.answer_note = payload.note.strip()
    check.answered_by_user_id = user.id
    check.answered_at = datetime.now(UTC)
    await db.commit()
    return await _one(db, check)


@router.post("/{check_id}/approve", response_model=CheckOut)
async def approve(user: User = Depends(require_permission("schools.manage")), check: Check = Depends(_check), db: AsyncSession = Depends(get_db)):
    _must_be(check, "waiting")
    school, _district = await _target(db, check)
    rerun = await _apply(db, check, school, user)
    await db.commit()
    await _run_again(rerun)
    return await _one(db, check)


@router.post("/{check_id}/reopen", response_model=CheckOut)
async def reopen(_: User = Depends(require_permission("schools.manage")), check: Check = Depends(_check), db: AsyncSession = Depends(get_db)):
    """Send a waiting answer, a "can't find" or a closed check back to the queue."""
    _must_be(check, "waiting", "cant_find", "closed")
    check.status = "open"
    await db.commit()
    return await _one(db, check)


@router.post("/{check_id}/revert", response_model=CheckOut)
async def revert(_: User = Depends(require_permission("schools.manage")), check: Check = Depends(_check), db: AsyncSession = Depends(get_db)):
    """Put the school's field back to what it was before the answer, and the
    check back in the queue. Refused when the field has changed since, so an
    edit made after the answer is never overwritten."""
    _must_be(check, "applied")
    school, _district = await _target(db, check)
    field = checks.KINDS[check.kind].field
    if getattr(school, field) != (check.after or {}).get(field):
        raise HTTPException(status.HTTP_409_CONFLICT, "The school has been edited since this answer was saved. Change it on the school instead.")
    setattr(school, field, (check.before or {}).get(field))
    check.status = "open"
    check.reverted_at = datetime.now(UTC)
    await db.commit()
    return await _one(db, check)


@router.post("/{check_id}/close", response_model=CheckOut)
async def close(_: User = Depends(require_permission("schools.manage")), check: Check = Depends(_check), db: AsyncSession = Depends(get_db)):
    """Take a check that no longer needs an answer out of the queue."""
    _must_be(check, "open", "waiting", "cant_find")
    check.status = "closed"
    await db.commit()
    return await _one(db, check)
