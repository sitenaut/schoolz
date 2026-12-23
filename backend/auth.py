import functools
import hashlib
import logging
import os
import secrets
import time
from datetime import UTC, datetime, timedelta

import anyio
import bcrypt
import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jwt import PyJWKClient
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import observability
from database import SessionLocal, get_db
from models import ApiKey, CaptureDevice, FamilyConnection, RolePermission, SiteSession, User, UserRole
from permissions import PERMISSION_KEYS, expand
from request_context import CodedHTTPException
from services import audit
from sites import SITES

logger = logging.getLogger(__name__)

AUTH_MODE = os.getenv("AUTH_MODE", "local")  # "local" | "supabase"
JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_ALGORITHM = "HS256"
JWT_EXPIRES_MINUTES = 60 * 24

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_JWT_AUDIENCE = os.getenv("SUPABASE_JWT_AUDIENCE", "authenticated")
BOOTSTRAP_ADMIN_EMAIL = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

# Admin-issued API keys (models.ApiKey). The prefix is what tells a key apart
# from a JWT before any verification runs.
API_KEY_PREFIX = "szk_"
_API_KEY_TOUCH_INTERVAL = timedelta(minutes=5)

# Backpack Capture's per-computer keys (models.CaptureDevice, connected in
# routers/capture_devices.py). A guardian's credential, not an admin's: it
# acts as the person who connected it, but only on the routes the extension
# calls - checked before the key is even looked up, so every other route
# refuses it whatever it is.
CAPTURE_KEY_PREFIX = "szc_"
CAPTURE_KEY_ROUTES = frozenset(
    {
        ("GET", "/students"),
        ("POST", "/bucket3/import"),
        ("POST", "/students/{student_id}/bucket3/capture-status"),
        ("POST", "/capture-devices/self/revoke"),
        ("POST", "/capture-devices/diagnostics"),
    }
)

# An app connected to a person's family (models.FamilyConnection, connected
# in routers/family_connections.py): read-only, and only the feed. Like a
# capture key it acts as the person who approved it and is refused before
# it is even looked up on every other route.
FAMILY_KEY_PREFIX = "szf_"
FAMILY_KEY_ROUTES = frozenset(
    {
        ("GET", "/family/feed"),
        ("POST", "/family-connections/self/revoke"),
    }
)

# A person's sign-in to another of our sites (models.SiteSession, handed over
# in routers/site_sessions.py): acts as them, but only on the routes that site
# lists in sites.SITES.
SITE_KEY_PREFIX = "szs_"

# An admin key (szk_) is narrowed to the admin permissions ticked on it, and
# none of those is the personal layer: whoever holds a key must not read its
# creator's children, invite someone to them, or delete the account. So, like
# a capture key, it is refused before it is even looked up on every route that
# no admin gate (key_gate) guards, apart from these. On a public route that
# reads as an anonymous visitor (get_optional_user).
API_KEY_ROUTES = frozenset(
    {
        ("GET", "/auth/me"),  # scripts/schoolz-api.sh asks who a key is
        ("POST", "/submissions"),  # its staff check narrows to the key's scope
    }
)
_key_routes: dict[int, bool] = {}

_jwks_client: PyJWKClient | None = None


def is_deployed() -> bool:
    """Running on Fly (prod), as opposed to the local stack or tests."""
    return bool(os.getenv("FLY_MACHINE_ID")) or os.getenv("APP_ENV") == "prod"


def check_deployed_auth_mode() -> None:
    """Refuse to start a deployed API in local auth mode. AUTH_MODE defaults
    to "local" when unset, and local mode means self-serve /auth/register,
    password logins and HS256 tokens signed with JWT_SECRET - a lost [env]
    line in fly.toml would quietly switch prod to it."""
    if not is_deployed():
        return
    raw = os.getenv("AUTH_MODE")
    if raw != "supabase":
        raise RuntimeError(f"AUTH_MODE must be 'supabase' when deployed, got {raw!r}; refusing to start")
    if not SUPABASE_URL:
        raise RuntimeError("SUPABASE_URL is not set; refusing to start with AUTH_MODE=supabase")


def prewarm_supabase_jwks() -> None:
    global _jwks_client
    if AUTH_MODE != "supabase" or not SUPABASE_URL:
        return
    client = _jwks_client = PyJWKClient(f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json")
    try:
        client.get_signing_keys()
    except Exception:
        # Best-effort warmup: verification fetches the keys itself.
        logger.warning("supabase_jwks_prewarm_failed", exc_info=True)


def mask_email(email: str | None) -> str | None:
    """Mask email for an unauthenticated preview, revealing only the domain.

    This feeds invite previews that require no auth at all - anyone holding
    the token sees this, not just the invitee - so the local part is never
    partially revealed: a single leaked character would let someone who
    already has a guessed address confirm it's an exact match.

    Examples:
      'student@chclc.org' -> '*****@chclc.org'
      'a@school.edu' -> '*****@school.edu'
    """
    if not email or "@" not in email:
        return email
    _, _, domain = email.strip().lower().partition("@")
    return f"*****@{domain}"


async def seed_admin() -> None:
    """Create a default admin user from env vars if one doesn't exist yet.

    Only applies in local auth mode - in prod, admin status comes from
    BOOTSTRAP_ADMIN_EMAIL matching a Supabase-authenticated login instead.
    """
    if AUTH_MODE != "local":
        return

    admin_email = os.getenv("ADMIN_EMAIL")
    admin_username = os.getenv("ADMIN_USERNAME")
    admin_password = os.getenv("ADMIN_PASSWORD")
    if not (admin_email and admin_username and admin_password):
        return

    async with SessionLocal() as db:
        result = await db.execute(
            select(User).where(or_(User.email == admin_email, User.username == admin_username))
        )
        if result.scalar_one_or_none():
            return

        db.add(
            User(
                email=admin_email,
                username=admin_username,
                password_hash=hash_password(admin_password),
                is_admin=True,
            )
        )
        await db.commit()
        logger.info("seeded_default_admin_user", extra={"username": admin_username})


async def hash_password_async(password: str) -> str:
    """bcrypt takes ~0.25s of CPU by design; in a worker thread, not on the loop."""
    return await anyio.to_thread.run_sync(hash_password, password)


async def verify_password_async(password: str, password_hash: str) -> bool:
    return await anyio.to_thread.run_sync(verify_password, password, password_hash)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_local_token(user_id: str) -> str:
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not set")
    now = datetime.now(UTC)
    payload = {"sub": user_id, "iat": now, "exp": now + timedelta(minutes=JWT_EXPIRES_MINUTES)}
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


# Clock slack when checking a token's times. PyJWT refuses a token whose
# `iat` is even a second ahead of this machine's clock, and clocks step: the
# WSL container's after a host sleep (random 401s in tests right after
# register), and Supabase's versus Fly's in prod.
JWT_LEEWAY_SECONDS = 30


def _decode_local_token(token: str) -> str:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM], leeway=JWT_LEEWAY_SECONDS)
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from None
    return payload["sub"]


async def _verify_supabase_token(token: str) -> dict:
    global _jwks_client
    client = _jwks_client
    if client is None:
        client = _jwks_client = PyJWKClient(f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json")
    try:
        # A cache miss fetches the key set over HTTP, synchronously (PyJWKClient
        # keeps it five minutes): off the event loop, or every request waits.
        signing_key = await anyio.to_thread.run_sync(client.get_signing_key_from_jwt, token)
    except jwt.PyJWKClientConnectionError:
        # The key set is unreachable: ask Supabase directly.
        return await _supabase_user(token)
    except jwt.PyJWTError:
        # Includes a key id the set lacks even after PyJWT refetched it (at
        # most every 30 s; Supabase publishes a standby key before rotating
        # to it). That used to ask Supabase too, so a made-up key id cost an
        # outbound call on every request, public routes included.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from None
    try:
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256", "ES256"],
            audience=SUPABASE_JWT_AUDIENCE,
            leeway=JWT_LEEWAY_SECONDS,
        )
    except jwt.PyJWTError:
        # Expired or forged. These used to fall through to /auth/v1/user too,
        # so any junk bearer token cost a round trip to Supabase.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from None


async def _supabase_user(token: str) -> dict:
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"Authorization": f"Bearer {token}"},
        )
    if resp.status_code != 200:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    body = resp.json()
    return {"sub": body["id"], "email": body.get("email")}


async def _find_supabase_user(db: AsyncSession, supabase_user_id: str, email: str) -> User | None:
    result = await db.execute(select(User).where(User.supabase_user_id == supabase_user_id))
    user = result.scalar_one_or_none()
    if user:
        return user

    if email:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if user:
            user.supabase_user_id = supabase_user_id
            await db.commit()
            await db.refresh(user)
            logger.info("supabase_identity_linked_existing_user", extra={"user_id": user.id})
            return user
    return None


async def _get_or_create_supabase_user(db: AsyncSession, claims: dict) -> User:
    supabase_user_id = claims["sub"]
    email = claims.get("email", "")

    user = await _find_supabase_user(db, supabase_user_id, email)
    if user:
        return user

    base_username = (email.split("@")[0] if email else supabase_user_id)[:56] or "user"
    candidate = base_username
    counter = 1
    while (await db.execute(select(User.id).where(User.username == candidate))).scalar_one_or_none():
        counter += 1
        candidate = f"{base_username}_{counter}"

    user = User(
        email=email or f"{supabase_user_id}@unknown.local",
        username=candidate,
        supabase_user_id=supabase_user_id,
        is_admin=bool(BOOTSTRAP_ADMIN_EMAIL and email == BOOTSTRAP_ADMIN_EMAIL),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        # A first sign-in sends several requests at once, and all of them
        # missed above: if another one created this person in the meantime,
        # that's the row (a new username would hit the same email).
        user = await _find_supabase_user(db, supabase_user_id, email)
        if user:
            return user
        # Otherwise the username was taken between the check and the insert.
        candidate = f"{base_username[:50]}_{secrets.token_hex(4)}"
        user = User(
            email=email or f"{supabase_user_id}@unknown.local",
            username=candidate,
            supabase_user_id=supabase_user_id,
            is_admin=bool(BOOTSTRAP_ADMIN_EMAIL and email == BOOTSTRAP_ADMIN_EMAIL),
        )
        db.add(user)
        await db.commit()

    await db.refresh(user)
    logger.info("user_created", extra={"user_id": user.id, "source": "supabase_autoprovision"})
    observability.user_created_total.add(1, {"source": "supabase_autoprovision"})
    return user


def generate_api_key() -> tuple[str, str, str]:
    """(plaintext, display prefix, sha256 hex). 32 random bytes, so a plain
    hash is enough - there's nothing to brute-force the way a password has."""
    plaintext = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return plaintext, plaintext[:12], hash_api_key(plaintext)


def hash_api_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


async def _authenticate_api_key(request: Request, db: AsyncSession, token: str) -> User:
    key = (await db.execute(select(ApiKey).where(ApiKey.key_hash == hash_api_key(token)))).scalar_one_or_none()
    now = datetime.now(UTC)
    if key is None or (key.expires_at is not None and key.expires_at <= now):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired API key")
    user = (await db.execute(select(User).where(User.id == key.created_by_user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired API key")
    if key.last_used_at is None or now - key.last_used_at > _API_KEY_TOUCH_INTERVAL:
        key.last_used_at = now
        await db.commit()
    request.state.api_key_id = key.id
    request.state.api_key_scope = frozenset(key.permissions or ())
    return user


def generate_capture_key() -> tuple[str, str, str]:
    """(plaintext, display prefix, sha256 hex), like generate_api_key."""
    plaintext = CAPTURE_KEY_PREFIX + secrets.token_urlsafe(32)
    return plaintext, plaintext[:12], hash_api_key(plaintext)


async def _authenticate_capture_key(request: Request, db: AsyncSession, token: str) -> User:
    route = getattr(request.scope.get("route"), "path", None)
    if (request.method, route) not in CAPTURE_KEY_ROUTES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "A Backpack Capture key can only send pages to schoolz")
    device = (
        await db.execute(select(CaptureDevice).where(CaptureDevice.key_hash == hash_api_key(token)))
    ).scalar_one_or_none()
    user = await db.get(User, device.user_id) if device else None
    if device is None or user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This computer isn't connected to schoolz any more")
    now = datetime.now(UTC)
    if device.last_used_at is None or now - device.last_used_at > _API_KEY_TOUCH_INTERVAL:
        device.last_used_at = now
        await db.commit()
    request.state.capture_device_id = device.id
    # A key, wherever keys are told apart from a browser session: never a
    # super admin, no admin permissions, no two-step prompt.
    request.state.api_key_scope = frozenset()
    return user


def generate_family_key() -> tuple[str, str, str]:
    """(plaintext, display prefix, sha256 hex), like generate_api_key."""
    plaintext = FAMILY_KEY_PREFIX + secrets.token_urlsafe(32)
    return plaintext, plaintext[:12], hash_api_key(plaintext)


async def _authenticate_family_key(request: Request, db: AsyncSession, token: str) -> User:
    route = getattr(request.scope.get("route"), "path", None)
    if (request.method, route) not in FAMILY_KEY_ROUTES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "A family connection key can only read the family feed")
    connection = (
        await db.execute(select(FamilyConnection).where(FamilyConnection.key_hash == hash_api_key(token)))
    ).scalar_one_or_none()
    user = await db.get(User, connection.user_id) if connection else None
    if connection is None or user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This app isn't connected to schoolz any more")
    now = datetime.now(UTC)
    if connection.last_used_at is None or now - connection.last_used_at > _API_KEY_TOUCH_INTERVAL:
        connection.last_used_at = now
        await db.commit()
    request.state.family_connection_id = connection.id
    # A key, like a capture key: never a super admin, no admin permissions.
    request.state.api_key_scope = frozenset()
    return user


def generate_site_key() -> tuple[str, str, str]:
    """(plaintext, display prefix, sha256 hex), like generate_api_key."""
    plaintext = SITE_KEY_PREFIX + secrets.token_urlsafe(32)
    return plaintext, plaintext[:12], hash_api_key(plaintext)


async def _authenticate_site_key(request: Request, db: AsyncSession, token: str) -> User:
    route = (request.method, getattr(request.scope.get("route"), "path", None))
    if not any(route in site.routes for site in SITES.values()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Open schoolz to do this")
    session = (
        await db.execute(select(SiteSession).where(SiteSession.key_hash == hash_api_key(token)))
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    site = SITES.get(session.site) if session else None
    user = await db.get(User, session.user_id) if session else None
    if session is None or site is None or user is None or session.expires_at <= now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Signed out. Sign in again")
    if route not in site.routes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Open schoolz to do this")
    if now - session.last_used_at > _API_KEY_TOUCH_INTERVAL:
        session.last_used_at = now
        session.expires_at = now + site.idle
        await db.commit()
    request.state.site_session_id = session.id
    # A key wherever admin power is decided: never a super admin, no admin
    # permissions. Its owner's own things are what it's for, so the routes
    # that refuse keys ask is_machine_key instead.
    request.state.api_key_scope = frozenset()
    return user


def key_gate(dependency):
    """Mark an admin gate an API key may reach. The gate still decides;
    a route with none of these refuses keys outright (API_KEY_ROUTES)."""
    dependency.key_gate = True
    return dependency


def _has_key_gate(dependant) -> bool:
    return any(getattr(dep.call, "key_gate", False) or _has_key_gate(dep) for dep in dependant.dependencies)


def _route_takes_api_keys(request: Request) -> bool:
    route = request.scope.get("route")
    if route is None:
        return False
    if (request.method, getattr(route, "path", None)) in API_KEY_ROUTES:
        return True
    takes = _key_routes.get(id(route))
    if takes is None:
        dependant = getattr(route, "dependant", None)
        takes = _key_routes[id(route)] = dependant is not None and _has_key_gate(dependant)
    return takes


def is_api_key_request(request: Request) -> bool:
    return getattr(request.state, "api_key_scope", None) is not None


def is_machine_key(request: Request) -> bool:
    """A key held by a program, not a person's sign-in to one of our sites."""
    return is_api_key_request(request) and getattr(request.state, "site_session_id", None) is None


async def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")

    if token.startswith(API_KEY_PREFIX):
        if not _route_takes_api_keys(request):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "An API key only works on admin endpoints")
        user = await _authenticate_api_key(request, db, token)
    elif token.startswith(CAPTURE_KEY_PREFIX):
        user = await _authenticate_capture_key(request, db, token)
    elif token.startswith(FAMILY_KEY_PREFIX):
        user = await _authenticate_family_key(request, db, token)
    elif token.startswith(SITE_KEY_PREFIX):
        user = await _authenticate_site_key(request, db, token)
    elif AUTH_MODE == "supabase":
        claims = await _verify_supabase_token(token)
        user = await _get_or_create_supabase_user(db, claims)
        # "aal2" once the session has passed a second factor (SZ-18). The
        # /auth/v1/user fallback doesn't say, which reads as not passed.
        request.state.aal = claims.get("aal")
        await audit.session_seen(request, db, claims.get("session_id"), claims.get("aal"))
    else:
        user_id = _decode_local_token(token)
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")

    # Read back by the http_request log line (main.py). Without it there
    # was nothing in the logs distinguishing an authenticated request from
    # an anonymous one - the first thing worth knowing about a bug that
    # only reproduces while logged in.
    request.state.user_id = user.id
    return user


async def get_optional_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """Like get_current_user, but returns None instead of raising - for
    public endpoints whose behavior only *changes* when someone happens to
    be logged in (e.g. GET /calendar defaulting to "my schools" for a
    logged-in guardian, vs. everything for an anonymous visitor), not
    endpoints that require a login at all."""
    if not token:
        return None
    try:
        return await get_current_user(request, token, db)
    except HTTPException:
        return None


@key_gate
async def require_super_admin(request: Request, user: User = Depends(get_current_user)) -> User:
    """Super admin = `User.is_admin`. Holds every permission and is the only
    tier that can manage users, roles and API keys. An API key never counts,
    even one a super admin created, so no key can mint admins or more keys."""
    if is_api_key_request(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "API keys can't manage users, roles or keys")
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Super admin access required")
    check_admin_mfa(request, user)
    return user


async def lock_super_admins(db: AsyncSession) -> set[str]:
    """The super admins' ids, their rows locked until the transaction ends.
    Anything that can remove one (a demotion, deleting an account) re-checks
    the last-one-left rule against this set: checked without the lock, two
    super admins demoting each other at once each still saw the other and
    left none."""
    rows = await db.execute(select(User.id).where(User.is_admin.is_(True)).order_by(User.id).with_for_update())
    return set(rows.scalars())


async def get_user_permissions(db: AsyncSession, user: User) -> set[str]:
    if user.is_admin:
        return set(PERMISSION_KEYS)
    rows = await db.execute(
        select(RolePermission.permission)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user.id)
    )
    return expand(set(rows.scalars().all()))


async def sees_scan_internals(request: Request, db: AsyncSession, user: User | None, manage: str) -> bool:
    """Whether a public GET that embeds scan jobs may show them whole: to an
    admin who can see scans or manage that area (the admin pages read these
    same routes). Everyone else gets `ScheduledJobOut.without_internals()`."""
    if user is None:
        return False
    return bool(await get_effective_permissions(request, db, user) & {"scans.view", manage})


async def get_effective_permissions(request: Request, db: AsyncSession, user: User) -> set[str]:
    """What this request may do: the user's permissions, narrowed to the API
    key's scope when it came in on a key. Intersected at request time, so
    demoting a key's creator shrinks the key with them."""
    perms = await get_user_permissions(db, user)
    scope = getattr(request.state, "api_key_scope", None)
    if scope is not None:
        perms &= expand(set(scope))
    return perms


# Two-step sign-in for admins (SZ-18). Super admins and anyone holding a
# role must have passed a second factor (the Supabase token's aal is
# "aal2") to use an admin endpoint. Guardians and students are never asked.
# MFA_ENFORCE unset: only logged (mfa_missing, once an hour per user), so
# admins can enroll first; MFA_ENFORCE=1: refused with code mfa_required.
# API keys are exempt: each is approved by a super admin in a browser
# session, and a script can't answer a code. Local auth mode has no MFA.
_MFA_LOG_EVERY_S = 3600.0
_mfa_logged: dict[str, float] = {}


def mfa_enforced() -> bool:
    return os.getenv("MFA_ENFORCE", "").strip().lower() in ("1", "true", "yes", "on")


def mfa_applies(request: Request) -> bool:
    return AUTH_MODE == "supabase" and not is_api_key_request(request)


def mfa_passed(request: Request) -> bool:
    return getattr(request.state, "aal", None) == "aal2"


def check_admin_mfa(request: Request, user: User) -> None:
    if not mfa_applies(request) or mfa_passed(request):
        return
    now = time.monotonic()
    last = _mfa_logged.get(user.id)
    if last is None or now - last > _MFA_LOG_EVERY_S:
        _mfa_logged[user.id] = now
        logger.warning(
            "mfa_missing",
            extra={"user_id": user.id, "path": request.url.path, "enforced": mfa_enforced()},
        )
    if mfa_enforced():
        raise CodedHTTPException(status.HTTP_403_FORBIDDEN, "Two-step sign-in is required for admin pages", "mfa_required")


@functools.cache
def require_permission(permission: str):
    """Dependency factory: the centrally-managed-data-sources gate. Creating
    or editing a District, School or newsletter, or triggering a scan, is an
    admin action - a super admin, or a user whose role grants `permission`.
    Cached so a test can override one gate by its identity."""
    if permission not in PERMISSION_KEYS:
        raise ValueError(f"Unknown permission {permission!r}")

    @key_gate
    async def _dep(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> User:
        if not (user.is_admin and not is_api_key_request(request)):
            if permission not in await get_effective_permissions(request, db, user):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
        check_admin_mfa(request, user)
        return user

    return _dep
