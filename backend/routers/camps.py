"""Summer camps on Localz: the camps page's list and signed-in reminders.

`POST /camps/search` is public and returns every camp the page could show
around a place at once (a few hundred at most): the phone filters by
subject and age and sorts closest first, so the server hears no more than
`/resources/nearby` does - a county and a box snapped to the half-degree
grid. Reminders are the personal layer: keyed on the account, refused to
API keys, deleted with the account. `GET /camps/reminder-counts` is the one
thing an admin sees of them: how many each camp has, never whose.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user, is_api_key_request, require_permission
from database import get_db
from models import CampDetails, CampReminder, ResourceService, User
from resources import camps
from resources.camps import CampFields, camp_fields
from routers.resources import Box, _escape_like

router = APIRouter(prefix="/camps", tags=["camps"])

MAX_RESULTS = 1000
MAX_REMINDERS = 50
# Where the camp list was researched (resources/summer_camps.json).
COVERED_COUNTIES = ("Camden", "Burlington", "Gloucester")


class CampSearchIn(BaseModel):
    county: str | None = Field(default=None, max_length=40)
    box: Box | None = None


class CampItemOut(CampFields):
    id: str
    name: str
    organization_name: str | None
    city: str | None
    latitude: float | None
    longitude: float | None
    source: str


class CampSearchOut(BaseModel):
    items: list[CampItemOut]
    total: int


class ReminderOut(BaseModel):
    resource_service_id: str
    name: str
    season_year: int | None
    created_at: datetime


class CampReminderCount(BaseModel):
    resource_service_id: str
    name: str
    reminders: int


class ReminderCountsOut(BaseModel):
    reminders: int
    people: int
    camps: list[CampReminderCount]


def _is_camp():
    """A camp, as a query filter; `resources.camps.is_camp` is the same rule for a loaded row."""
    return or_(ResourceService.taxonomy_codes.contains([camps.CAMP_CODE]), CampDetails.resource_service_id.is_not(None))


def _in_county(county: str):
    return or_(
        ResourceService.listed_in_counties.contains([county]),
        func.array_to_string(ResourceService.service_areas, "|").ilike(f"%{_escape_like(county)} County%", escape="\\"),
    )


@router.post("/search", response_model=CampSearchOut)
async def search_camps(body: CampSearchIn, db: AsyncSession = Depends(get_db)) -> CampSearchOut:
    where = []
    if body.box is None and not body.county:
        # No place picked yet: the counties the camp list covers.
        where.append(or_(*(_in_county(c) for c in COVERED_COUNTIES)))
    if body.box is not None:
        where.append(and_(ResourceService.address_kind.is_distinct_from("confidential"), body.box.contains()))
    if body.county:
        where.append(and_(ResourceService.latitude.is_(None), _in_county(body.county.strip())))
    rows = (
        await db.execute(
            select(ResourceService, CampDetails)
            .outerjoin(CampDetails, CampDetails.resource_service_id == ResourceService.id)
            .where(ResourceService.status == "active", _is_camp(), or_(*where))
            .order_by(func.lower(ResourceService.name), ResourceService.id)
            .limit(MAX_RESULTS)
        )
    ).all()
    items = []
    for row, details in rows:
        hidden = row.address_kind == "confidential"
        items.append(
            CampItemOut(
                id=row.id,
                name=row.name,
                organization_name=row.organization_name,
                city=None if hidden else row.city,
                latitude=None if hidden or row.latitude is None else round(row.latitude, 3),
                longitude=None if hidden or row.longitude is None else round(row.longitude, 3),
                source=row.source,
                **camp_fields(details),
            )
        )
    return CampSearchOut(items=items, total=len(items))


async def reminder_owner(request: Request, user: User = Depends(get_current_user)) -> User:
    if is_api_key_request(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "API keys can't reach camp reminders")
    return user


@router.get("/reminders", response_model=list[ReminderOut])
async def list_reminders(user: User = Depends(reminder_owner), db: AsyncSession = Depends(get_db)) -> list[ReminderOut]:
    rows = (
        await db.execute(
            select(CampReminder, ResourceService.name)
            .join(ResourceService, ResourceService.id == CampReminder.resource_service_id)
            .where(CampReminder.user_id == user.id)
            .order_by(func.lower(ResourceService.name))
        )
    ).all()
    return [
        ReminderOut(resource_service_id=r.resource_service_id, name=name, season_year=r.season_year, created_at=r.created_at)
        for r, name in rows
    ]


@router.put("/reminders/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_reminder(service_id: str, user: User = Depends(reminder_owner), db: AsyncSession = Depends(get_db)) -> Response:
    found = (
        await db.execute(
            select(ResourceService, CampDetails)
            .outerjoin(CampDetails, CampDetails.resource_service_id == ResourceService.id)
            .where(ResourceService.id == service_id, ResourceService.status == "active", _is_camp())
        )
    ).first()
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Camp not found")
    _, details = found
    existing = await db.scalar(
        select(CampReminder).where(CampReminder.user_id == user.id, CampReminder.resource_service_id == service_id)
    )
    if existing is None:
        count = await db.scalar(select(func.count()).select_from(CampReminder).where(CampReminder.user_id == user.id))
        if (count or 0) >= MAX_REMINDERS:
            raise HTTPException(status.HTTP_409_CONFLICT, f"At most {MAX_REMINDERS} camp reminders")
        db.add(CampReminder(user_id=user.id, resource_service_id=service_id,
                            season_year=details.season_year if details else None))
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/reminders/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_reminder(service_id: str, user: User = Depends(reminder_owner), db: AsyncSession = Depends(get_db)) -> Response:
    await db.execute(
        delete(CampReminder).where(CampReminder.user_id == user.id, CampReminder.resource_service_id == service_id)
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/reminder-counts", response_model=ReminderCountsOut)
async def reminder_counts(
    _: User = Depends(require_permission("analytics.view")), db: AsyncSession = Depends(get_db)
) -> ReminderCountsOut:
    """How many reminders each camp has, most first, for the visit report:
    which camps families are waiting on. Counts only. Whose reminders they are
    stays with the account (`/privacy`: "Only you can see your reminders"), so
    nothing here names or numbers a person."""
    rows = (
        await db.execute(
            select(ResourceService.id, ResourceService.name, func.count())
            .join(CampReminder, CampReminder.resource_service_id == ResourceService.id)
            .group_by(ResourceService.id, ResourceService.name)
            .order_by(func.count().desc(), func.lower(ResourceService.name), ResourceService.id)
        )
    ).all()
    people = await db.scalar(select(func.count(func.distinct(CampReminder.user_id))))
    return ReminderCountsOut(
        reminders=sum(count for _, _, count in rows),
        people=people or 0,
        camps=[CampReminderCount(resource_service_id=id_, name=name, reminders=count) for id_, name, count in rows],
    )
