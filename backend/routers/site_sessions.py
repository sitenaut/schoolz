"""Signing in to another of our sites with a schoolz account
(docs/SITES_DESIGN.md).

The OAuth authorization-code flow with PKCE, between our own sites:

1. The site keeps a random `verifier` and `state` and opens schoolz's
   /continue page with the verifier's SHA-256, the `challenge`.
2. The signed-in person presses Continue, and `POST /authorize` stores a
   one-time code for them. The page sends the browser to the site's callback,
   an address from sites.py and never from the request.
3. The site checks `state` and trades the code and `verifier` at
   `POST /token` for its own key (`szs_`), good only for that site's routes.

A stranger's /continue link hands them nothing: the code goes to our site in
the victim's browser, which has no matching `state`, and is no use without
the verifier the stranger never sent.
"""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import generate_site_key, get_current_user, get_user_permissions, hash_api_key, is_deployed
from database import get_db
from models import SiteSession, SiteSignInCode, User
from services import audit
from sites import SITES, Site

router = APIRouter(prefix="/site-sessions", tags=["site-sessions"])

CODE_TTL = timedelta(seconds=60)
CALLBACK_PATH = "/signed-in"
# More than any person has; the least recently used goes first.
MAX_PER_USER = 50


class AuthorizeIn(BaseModel):
    site: str = Field(max_length=20)
    # base64url(sha256(verifier)), no padding
    challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class AuthorizeOut(BaseModel):
    code: str
    callback_url: str


class TokenIn(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    verifier: str = Field(min_length=43, max_length=128)


class TokenOut(BaseModel):
    key: str
    site: str


class SelfOut(BaseModel):
    site: str
    email: str
    preferred_language: str | None
    # Someone who helps run schoolz: their visits are counted as the team's.
    staff: bool


class SiteSessionOut(BaseModel):
    id: str
    site: str
    device: str | None
    created_at: datetime
    last_used_at: datetime


# First match wins: an Android or Chromebook also says "Linux", an iPhone
# "Mac OS X".
_DEVICES = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("CrOS", "Chromebook"),
    ("Windows", "Windows"),
    ("Macintosh", "Mac"),
    ("Linux", "Linux"),
)


def device_label(user_agent: str | None) -> str | None:
    """The kind of device, so a person can tell their sign-ins apart. The
    browser's full description is never stored."""
    return next((label for mark, label in _DEVICES if mark in (user_agent or "")), None)


def _challenge_for(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def shown_email(email: str) -> str:
    """Enough for a person to recognise their own address."""
    return re.sub(r"^(.)[^@]*", r"\1***", email)


def _site(key: str) -> Site:
    site = SITES.get(key)
    if site is None or (is_deployed() and not site.live):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such site")
    return site


@router.post("/authorize", response_model=AuthorizeOut)
async def authorize(payload: AuthorizeIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The person pressed Continue on schoolz."""
    site = _site(payload.site)
    now = datetime.now(UTC)
    # One open code per person and site, and none left over from anyone.
    await db.execute(
        delete(SiteSignInCode).where(
            (SiteSignInCode.expires_at < now)
            | ((SiteSignInCode.user_id == user.id) & (SiteSignInCode.site == site.key))
        )
    )
    code = secrets.token_urlsafe(32)
    db.add(
        SiteSignInCode(
            user_id=user.id,
            site=site.key,
            code_hash=hash_api_key(code),
            challenge=payload.challenge,
            expires_at=now + CODE_TTL,
        )
    )
    await db.commit()
    origin = site.origin if is_deployed() else site.local_origin
    return AuthorizeOut(code=code, callback_url=origin + CALLBACK_PATH)


@router.post("/token", response_model=TokenOut)
async def token(payload: TokenIn, request: Request, db: AsyncSession = Depends(get_db)):
    """The site trades its code for a key. The code is spent by the first try,
    right or wrong: the DELETE hands the row to one caller only."""
    now = datetime.now(UTC)
    row = (
        await db.execute(
            delete(SiteSignInCode)
            .where(SiteSignInCode.code_hash == hash_api_key(payload.code))
            .returning(SiteSignInCode.user_id, SiteSignInCode.site, SiteSignInCode.challenge, SiteSignInCode.expires_at)
        )
    ).first()
    await db.commit()
    if (
        row is None
        or row.expires_at <= now
        or row.site not in SITES
        or not hmac.compare_digest(row.challenge, _challenge_for(payload.verifier))
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This sign-in has expired. Try again.")

    plaintext, prefix, digest = generate_site_key()
    session = SiteSession(
        user_id=row.user_id,
        site=row.site,
        device=device_label(request.headers.get("user-agent")),
        key_prefix=prefix,
        key_hash=digest,
        created_at=now,
        last_used_at=now,
        expires_at=now + SITES[row.site].idle,
    )
    db.add(session)
    await db.flush()
    extra = (
        select(SiteSession.id)
        .where(SiteSession.user_id == row.user_id)
        .order_by(SiteSession.last_used_at.desc(), SiteSession.created_at.desc())
        .offset(MAX_PER_USER)
    )
    await db.execute(
        delete(SiteSession).where(
            SiteSession.user_id == row.user_id, (SiteSession.expires_at <= now) | SiteSession.id.in_(extra)
        )
    )
    await db.commit()
    audit.note(request, "site_session.issued", site_session_id=session.id, site=session.site, user_id=session.user_id)
    return TokenOut(key=plaintext, site=session.site)


async def _own_session(request: Request, db: AsyncSession) -> SiteSession:
    session_id = getattr(request.state, "site_session_id", None)
    session = await db.get(SiteSession, session_id) if session_id else None
    if session is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only one of our other sites can ask this")
    return session


@router.get("/self", response_model=SelfOut)
async def read_self(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Who a site is signed in as: only what its header needs."""
    session = await _own_session(request, db)
    return SelfOut(
        site=session.site,
        email=shown_email(user.email),
        preferred_language=user.preferred_language,
        staff=bool(await get_user_permissions(db, user)),
    )


@router.post("/self/revoke", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_self(request: Request, _user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """A site's own Sign out: ends the sign-in it was called with."""
    await db.delete(await _own_session(request, db))
    await db.commit()


@router.get("", response_model=list[SiteSessionOut])
async def list_sessions(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.execute(
        select(SiteSession)
        .where(SiteSession.user_id == user.id, SiteSession.expires_at > datetime.now(UTC))
        .order_by(SiteSession.last_used_at.desc())
    )
    return [
        SiteSessionOut(id=s.id, site=s.site, device=s.device, created_at=s.created_at, last_used_at=s.last_used_at)
        for s in rows.scalars().all()
    ]


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def end_all(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Signing out of schoolz, or changing the password: every site at once,
    and any code still on its way to one."""
    await db.execute(delete(SiteSignInCode).where(SiteSignInCode.user_id == user.id))
    await db.execute(delete(SiteSession).where(SiteSession.user_id == user.id))
    await db.commit()


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def end_one(session_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    session = await db.get(SiteSession, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such sign-in")
    await db.delete(session)
    await db.commit()
