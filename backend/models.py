import re
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    select,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, validates

from crypto import EncryptedText
from database import Base


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid.uuid4())


def normalize_name(value: str) -> str:
    return " ".join(value.strip().lower().split())


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "school"


_SCHOOL_NAME_SUFFIXES = [
    r"\s+International Middle School$",
    r"\s+Early Childhood Center$",
    r"\s+Elementary School$",
    r"\s+Middle School$",
    r"\s+High School$",
    r"\s+Elementary$",
]


def derive_school_short_name(full_name: str, district_name: str | None = None) -> str:
    """Best-effort default for School.short_name: strips the district name
    prefix and generic institution-type suffix, and a leading single-letter
    initial (e.g. "A. Russell Knight" -> "Russell Knight"). Not perfect for
    every real name (e.g. "Henry C. Beck Middle School" -> "Henry C. Beck",
    not "Beck") - short_name is meant to be manually corrected via
    PATCH /schools/{id} when the default doesn't match what a guardian
    actually wants to see, not treated as always-correct."""
    name = full_name.strip()
    if district_name and name.lower().startswith(district_name.strip().lower()):
        name = name[len(district_name.strip()):].strip()
    for pattern in _SCHOOL_NAME_SUFFIXES:
        name = re.sub(pattern, "", name, flags=re.IGNORECASE)
    name = re.sub(r"^[A-Z]\.\s+", "", name)
    return name.strip() or full_name.strip()


def student_match_key(first_name: str, last_name: str, student_id: str) -> str:
    return f"{normalize_name(first_name)}|{normalize_name(last_name)}|{student_id.strip()}"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # Only set in local auth mode (bcrypt hash). Null for users provisioned via Supabase.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Set when this row was provisioned from a Supabase-authenticated login (prod).
    supabase_user_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # "es", "zh", "ko", "hi" etc., or null if never chosen. See services/i18n.py.
    preferred_language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Gradez's To do list for this person: "next" (today and the next school
    # day) or "week" (everything open). Null until they pick; the page then
    # opens on "next" for a student and "week" for a guardian.
    todo_view: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Local auth mode only (prod's Supabase handles its own reset emails):
    # a one-shot token from POST /auth/forgot-password, cleared on use.
    password_reset_token: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    password_reset_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class Role(Base):
    """An admin role: a named bundle of permission keys (permissions.py).
    Only a super admin (User.is_admin) can create roles or assign them."""

    __tablename__ = "roles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    permission: Mapped[str] = mapped_column(String(64), primary_key=True)


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)


class ApiKey(Base):
    """A bearer credential for scripts and agents, created by a super admin in
    /admin → API keys. Acts as its creator, narrowed to `permissions` (and to
    whatever the creator still holds at request time), and never reaches
    super-admin endpoints. Only the SHA-256 of the key is stored; the
    plaintext is shown once, at creation."""

    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    permissions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SiteSession(Base):
    """One person's sign-in to another of our sites, on one device
    (docs/SITES_DESIGN.md, routers/site_sessions.py). Its key acts as them
    only on that site's routes (sites.SITES). Only the SHA-256 is stored;
    removing the row signs that device out of that site."""

    __tablename__ = "site_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    site: Mapped[str] = mapped_column(String(20), nullable=False)
    # The kind of device ("iPhone"), so a person can tell their sign-ins apart.
    device: Mapped[str | None] = mapped_column(String(20), nullable=True)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SiteSignInCode(Base):
    """The one-time code that carries a sign-in from schoolz to a site, good
    for a minute. Only its SHA-256 is stored, and using it deletes it."""

    __tablename__ = "site_sign_in_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    site: Mapped[str] = mapped_column(String(20), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    challenge: Mapped[str] = mapped_column(String(43), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApiKeyRequest(Base):
    """A pending device-flow login (`scripts/schoolz-api.sh login`): the
    script holds `device_code` and polls; a super admin approves by
    `user_code` in the browser. The key is minted only when the script
    collects it, so its plaintext is never stored, even briefly."""

    __tablename__ = "api_key_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    device_code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    client_name: Mapped[str] = mapped_column(String(100), nullable=False)
    requested_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # pending | approved | denied | issued
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    key_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    permissions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    key_expires_in_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    api_key_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True)


class CaptureDevice(Base):
    """A computer's Backpack Capture, connected to one person's account
    (routers/capture_devices.py) - the way a parent who doesn't sign in with
    Google connects it without typing a password into the extension. Its key
    reaches only the routes in auth.CAPTURE_KEY_ROUTES: send pages, list
    this person's children, report how an update went. Only the SHA-256 is
    stored; removing the row disconnects that computer."""

    __tablename__ = "capture_devices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CaptureDeviceRequest(Base):
    """A pending "Connect to schoolz" from Backpack Capture: the extension
    holds `device_code` and polls; the person, signed in to schoolz in the
    tab it opened, presses Connect on `user_code`. The key is minted only
    when the extension collects it, so its plaintext is never stored."""

    __tablename__ = "capture_device_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    device_code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    client_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # routers/capture_devices.requester_ip_hash: the per-connection cap on open requests.
    requester_ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # pending | approved | denied | issued
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    capture_device_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("capture_devices.id", ondelete="SET NULL"), nullable=True
    )


class FamilyConnection(Base):
    """An app connected to one person's family (routers/family_connections.py):
    billz, the owner's household app, reading that person's children, their
    schools, school days, schoolwork and grades through GET /family/feed and
    nothing else (auth.FAMILY_KEY_ROUTES). Experimental, so only a super
    admin can approve one, and the feed refuses a key whose person is no
    longer one. Only the SHA-256 is stored; removing the row disconnects it."""

    __tablename__ = "family_connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FamilyConnectionRequest(Base):
    """A pending connect from an app: it holds `device_code` and polls; a
    super admin approves `user_code` in the browser. The key is minted only
    when the app collects it, so its plaintext is never stored."""

    __tablename__ = "family_connection_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    device_code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    client_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # routers/family_connections.requester_ip_hash: the per-connection cap on open requests.
    requester_ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # pending | approved | denied | issued
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    family_connection_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("family_connections.id", ondelete="SET NULL"), nullable=True
    )


class CaptureDiagnostic(Base):
    """An update's own step-by-step log, sent by Backpack Capture after each
    update (routers/capture_devices.py), for working out why one went wrong:
    which Google account numbers it opened, what each turned out to be,
    where it stopped, what it sent, plus the short summary My family shows
    the parent. Never page text, and never anything about a Google account
    that isn't one of the children's (the extension leaves those out). Read
    by support.view. Deleted after capture_devices.DIAGNOSTICS_KEEP, or
    REPORTED_KEEP once the parent reported a problem with it."""

    __tablename__ = "capture_diagnostics"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    capture_device_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("capture_devices.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)
    extension_version: Mapped[str] = mapped_column(String(20), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # When the parent pressed Report a problem on My family for this update.
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SecretAccessRequest(Base):
    """A request to use the prod secrets vault (`scripts/prod-secrets.sh run`):
    a script or agent says why, what it will run and which secrets it needs; a
    super admin approves in the browser (usually a phone) and only then is the
    one-time unlock key handed over. Doubles as the audit log, so rows are
    kept, never deleted. Holds no secret values and not the unlock key."""

    __tablename__ = "secret_access_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    device_code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    client_name: Mapped[str] = mapped_column(String(100), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    # Exactly what the requester says it will run once unlocked; shown to the approver.
    command: Mapped[str] = mapped_column(String(1000), nullable=False)
    secret_names: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    requested_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The identity the request was made as; only that same key may collect.
    requested_by_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    api_key_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True)
    # pending | approved | denied | collected
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Student(Base):
    """Canonical record for a real child. Shared across every guardian who
    matches or is invited onto it - never owned by a single guardian.

    NOTE: no `user_id` column yet for the student's own login (that's a
    planned follow-up, not built in this pass - see CLAUDE.md).
    """

    __tablename__ = "students"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    student_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Cached display copy of the chosen School's name at add-time.
    # school_id (required at the API layer, chosen from a dropdown of
    # tracked schools - a child attends exactly one at a time) is the real
    # link; this column exists only so student listings don't need a join.
    school_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    school_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("schools.id", ondelete="SET NULL"), nullable=True)
    # normalize_name(first)|normalize_name(last)|student_id.strip() - how a
    # second guardian entering the same child gets auto-matched to this row
    # instead of creating a duplicate.
    match_key: Mapped[str] = mapped_column(String(400), unique=True, index=True, nullable=False)
    # Graduating class year (e.g. 2027), high-school students only - typed
    # on My family or derived from a Genesis grade level via the same
    # Jul-Jun school-year boundary used elsewhere in this app. Deliberately
    # the graduating year, not the current grade number: the school's own
    # materials describe multi-year things ("Fall of junior year") relative
    # to the cohort, and a grade number silently means a different set of
    # kids every July while "Class of 2027" never does. Drives the default
    # class page a signed-in guardian lands on
    # (/schools/{slug}/class-of-{grad_year}) - null just means no default,
    # the pages still work when reached directly.
    grad_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The student's own schoolz login, if a guardian has granted one (see
    # StudentAccountInvite). A student account *is* this pointer - not a
    # guardian link, not a separate account type - so a student sees the
    # exact same bucket3 data their guardians do, never a copy.
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class StudentAccountInvite(Base):
    """A guardian's invite for the student themselves to log in. Same token
    + 7-day expiry shape as GuardianInvite, but a different relationship:
    accepting sets Student.user_id (the accepter *is* the student) rather
    than adding a GuardianStudentLink. Accepting requires the logged-in
    account's email to match invitee_email - unlike a guardian invite, a
    forwarded link here would hand someone a child's identity, not just a
    shared view."""

    __tablename__ = "student_account_invites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    invited_by_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    invitee_email: Mapped[str] = mapped_column(String(255), nullable=False)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # "pending" | "accepted" | "revoked" | "expired"
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GuardianStudentLink(Base):
    """One guardian's own link to a student. Deleting this row only removes
    that guardian's access/view - it never touches the Student row or any
    other guardian's link to the same student."""

    __tablename__ = "guardian_student_links"
    __table_args__ = (UniqueConstraint("guardian_user_id", "student_id", name="uq_guardian_student"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    guardian_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id"), nullable=False)
    # "created" (first guardian to add this student), "auto_matched" (entered
    # the same name+student_id as an existing record), "invite_accepted"
    # (accepted another guardian's invite to this specific student).
    linked_via: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class GuardianInvite(Base):
    """A per-child invite: grants the accepting user a GuardianStudentLink
    to exactly one student, without them needing to know the student ID."""

    __tablename__ = "guardian_invites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id"), nullable=False)
    inviter_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    invitee_email: Mapped[str] = mapped_column(String(255), nullable=False)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # "pending" | "accepted" | "revoked"
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GmailToken(Base):
    """One connected Gmail account. A user may connect multiple accounts -
    PK is (user_id, google_email), not just user_id."""

    __tablename__ = "gmail_tokens"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), primary_key=True)
    google_email: Mapped[str] = mapped_column(String(255), primary_key=True)
    # Encrypted at rest once DATA_ENCRYPTION_KEYS is set (crypto.py).
    access_token: Mapped[str] = mapped_column(EncryptedText, nullable=False)
    refresh_token: Mapped[str] = mapped_column(EncryptedText, nullable=False)
    token_expiry: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class OAuthState(Base):
    """One outstanding Gmail connect: the nonce in the OAuth `state` it was
    sent with. The callback deletes the row to use it, so a state works once
    (routers/gmail.py)."""

    __tablename__ = "oauth_states"

    nonce: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ScheduledJob(Base):
    """A recurring job definition. `kind` maps to a handler in
    scheduler/registry.py; `params` is handler-specific config.

    `owner_user_id` is nullable so a future system-wide job (no single
    owner) is representable, but every job created through the API today
    always has one - self-service, not admin-curated like billz."""

    __tablename__ = "scheduled_jobs"
    __table_args__ = (UniqueConstraint("owner_user_id", "kind", "name", name="uq_scheduled_job_owner_kind_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cron_expr: Mapped[str] = mapped_column(String(100), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="America/New_York", nullable=False)
    params: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # "success" | "warning" | "error" | "running" | "skipped" | "queued"
    last_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Set by a run-now when runs go through the scheduler process
    # (runner.run_job_now); the scheduler clears it as it starts the run.
    run_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String, nullable=True)
    # Stable, groupable reason for the last run's failure/warning - see
    # scheduler/errors.py. Null for a success (or a warning with no
    # parseable code, e.g. a bare "WARNING:" - see parse_warning()).
    last_error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A job that should fire exactly once, then turn itself off - added for
    # Smore newsletters whose URL is discarded and replaced with a brand
    # new one every issue (confirmed real for most schools, not just the
    # documented Cooper/Clara Barton exceptions - e.g. Beck already has two
    # separate tracked URLs). Re-scanning a dead URL forever on a cron is
    # pointless for those; the runner (`_finalize`) disables the job the
    # moment its first run finishes, regardless of outcome. Generic on
    # `ScheduledJob` rather than Smore-specific since any job kind could
    # plausibly want a single-shot run.
    run_once: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class JobRun(Base):
    __tablename__ = "job_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # "running" | "success" | "error" | "skipped"
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String, nullable=True)
    # See scheduler/errors.py: classify_exception() for an error, parse_warning()
    # for a warning. error_stage is only set for a real error (fetch/parse/
    # extract/persist/unknown), null for a warning or success.
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    error_stage: Mapped[str | None] = mapped_column(String(20), nullable=True)
    log_excerpt: Mapped[str | None] = mapped_column(String, nullable=True)
    # "cron" | "manual" | "catchup" | "first_run" | "imported" (a history row
    # written by services/config_results.py; nothing ran here)
    triggered_by: Mapped[str] = mapped_column(String(20), default="cron", nullable=False)
    # Set once at run start, independent of the handler's own transaction -
    # if the process is OOM-killed/crashed mid-run, the reaper's generic
    # "process exited mid-run" message otherwise has no pointer back to
    # which Fly machine or Grafana trace to go look at. FLY_MACHINE_ID (or
    # hostname locally); OTel trace id as 32-char hex.
    machine_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Bumped by scheduler/progress.py each time a long-running handler
    # checkpoints an interim summary into log_excerpt. The reaper never
    # touches log_excerpt, so a crash mid-run leaves whatever was last
    # checkpointed here instead of nothing - and this timestamp says how
    # stale that snapshot is relative to when the process actually died.
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SchedulerHeartbeat(Base):
    """One row, written by the scheduler on every reconcile tick (30s). The
    "scheduler is down" alert reads it through Grafana's Postgres datasource,
    so it still fires when the process is gone *and* when telemetry export
    is broken - a metric heartbeat goes silent in both cases alike."""

    __tablename__ = "scheduler_heartbeats"

    id: Mapped[str] = mapped_column(String(20), primary_key=True, default="scheduler")
    machine_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LlmUsage(Base):
    """One Claude (or other model) call's token counts, written by
    services/llm_ledger.py from observability.record_llm_call. It is what the
    daily cost report prices: per purpose and model, which Anthropic's bill
    can't break down. Only calls that returned a reply are here - a call that
    timed out is billed but has no usage to record. No school, user or child
    data: purpose and model only. Kept 90 days."""

    __tablename__ = "llm_usage"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    service: Mapped[str | None] = mapped_column(String(40), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class EmailScanner(Base):
    """One configured recurring Gmail search: filters + a `purpose` telling
    the processor registry how to handle each new matched message. Paired
    1:1 with a ScheduledJob (kind="email.scan", params={"scanner_id": id})."""

    __tablename__ = "email_scanners"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    google_email: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # OR'd within each list, AND'd across lists; raw_query appended verbatim.
    from_contains: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    subject_contains: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    body_contains: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    raw_query: Mapped[str | None] = mapped_column(String(500), nullable=True)
    lookback_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    # "school_email" for now - see services/email_processors/
    purpose: Mapped[str] = mapped_column(String(50), nullable=False)
    # Optional - set when a scanner is dedicated to one school's mail (the
    # normal case: a scanner named "X SMORE" filtering on that school's own
    # newsletter subject line). Lets the school_email processor deterministically
    # attribute any Smore link it finds to this school instead of leaving a
    # newly-discovered SmoreNewsletter unlinked and unscheduled every time.
    school_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("schools.id", ondelete="SET NULL"), nullable=True)
    scheduled_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Which kinds of newsletter link it keeps (services/email_links.py
    # LINK_KINDS). Links are all a scan keeps from a message (migration 0117).
    link_kinds: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["smore"], server_default='["smore"]', nullable=False)
    # The latest run's accounting (services/email_scanner.py:run_scanner):
    # the Gmail search it ran and counts. Never anything from a message.
    last_run: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class EmailScannerMatch(Base):
    """Idempotency/audit ledger: one row per Gmail message a scanner has
    ever seen, so re-runs never reprocess the same message twice. Since
    0117 a scan writes only the message id, when it arrived and what came
    of it; sender, subject and snippet are left empty (0118 blanked the
    rows from before)."""

    __tablename__ = "email_scanner_matches"
    __table_args__ = (UniqueConstraint("scanner_id", "message_id", name="uq_email_scanner_matches_msg"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    scanner_id: Mapped[str] = mapped_column(String(36), ForeignKey("email_scanners.id", ondelete="CASCADE"), nullable=False)
    message_id: Mapped[str] = mapped_column(String(100), nullable=False)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    snippet: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # "pending" | "ok" | "skipped" | "error"
    processor_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    processor_error: Mapped[str | None] = mapped_column(String, nullable=True)
    artifact_kind: Mapped[str | None] = mapped_column(String(50), nullable=True)
    artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SchoolEmailMessage(Base):
    """The `school_email` purpose's artifact: the newsletter links one
    message held (services/email_links.py), written only when it held any.
    Since 0117 nothing else from the message is kept - sender, subject and
    body_text stay empty and no endpoint returns them (0118 blanked the
    rows from before)."""

    __tablename__ = "school_email_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    scanner_id: Mapped[str] = mapped_column(String(36), ForeignKey("email_scanners.id", ondelete="CASCADE"), nullable=False)
    gmail_message_id: Mapped[str] = mapped_column(String(100), nullable=False)
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    body_text: Mapped[str | None] = mapped_column(String, nullable=True)
    # Smore (or similar hosted-newsletter) links found in the body, if any -
    # e.g. [{"url": "...", "fetched": false}]. Populated by the school_email
    # processor; a follow-up pass fetches+parses each into SmoreBlock rows.
    newsletter_links: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class District(Base):
    """A school district (e.g. Cherry Hill Public Schools). Some resources
    are published at the district level and apply to every school of a
    given type within it - lunch menus are the first confirmed case: one
    PDF per (district, school_type, month), not one per school. Modeling
    the district explicitly is what makes that lookup possible without the
    parent ever needing to know or care that it's shared."""

    __tablename__ = "districts"
    # A district is its state plus its name: "Washington Township School
    # District" exists in several New Jersey counties and in other states, so
    # the name alone cannot be the identity. NJ is the default - every district
    # tracked so far is there - and anywhere a district is matched by name
    # (seed imports, results export) the state comes with it.
    __table_args__ = (
        UniqueConstraint("state", "name", name="uq_districts_state_name"),
        UniqueConstraint("state", "state_code", name="uq_districts_state_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    state: Mapped[str] = mapped_column(String(2), nullable=False, default="NJ", server_default="NJ")
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Page listing current breakfast/lunch menu PDFs by grade band - the
    # entry point for services/lunch_menu.py's discovery step.
    food_services_menu_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    scheduled_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Direct .ics feed URLs for the district's own calendars - [{"name":
    # str, "url": str}, ...]. Confirmed real for Cherry Hill: a district can
    # publish more than one (its main events calendar - holidays, early
    # dismissals, in-service days, closures - plus e.g. a separate
    # elementary specials rotation calendar), and a Finalsite calendar
    # widget's visible "Subscribe" button only ever reveals its feed URL
    # via a clipboard write, never a plain link in the page (see
    # services/district_calendar.py for how these were actually found).
    ics_feeds: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    # Towns whose kids attend this district's schools - what the school
    # picker groups by, because families think in towns, not districts: a
    # Voorhees family's K-8 schools and high school are two different
    # districts (Voorhees Township, then Eastern Regional, which also serves
    # Berlin and Gibbsboro).
    towns: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    # The district's SchoolCafé site short name (the path segment in
    # www.schoolcafe.com/<SHORTNAME>/menus) - an alternative to
    # food_services_menu_url's PDFs for districts that publish menus there.
    schoolcafe_shortname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    schoolcafe_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    calendar_scan_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Page listing interim/marking-period/report-card dates per school tier
    # (High/Middle/Grades K-5/Preschool) - parsed deterministically via real
    # HTML <table> elements, not an LLM pass (services/marking_period.py).
    marking_period_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    marking_period_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # District's own directory of preschool provider locations (mostly
    # private third-party sites, not chclc.org - see services/
    # preschool_locations.py) and its central preschool administration
    # staff page (services/preschool_team.py). Neither is a Finalsite site
    # in the school_info/staff_roster/documents sense, so these get their
    # own dedicated scans rather than reusing those.
    preschool_locations_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    preschool_locations_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    preschool_team_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    preschool_team_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Nav page linking the shared East/West high school day-rotation PDF
    # (services/hs_rotation.py) - one page covers both high schools.
    hs_rotation_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    hs_rotation_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Page that links the district's school-year calendar PDF, for a district
    # with no ICS feed (services/district_calendar_pdf.py). The page is tracked,
    # not the file: the PDF's URL changes every year.
    calendar_pdf_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    calendar_pdf_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # The district's transportation department page tree (services/
    # transportation.py) - office contact, late buses, delay policy,
    # bus stop changes, lost items. One page tree serves every school.
    transportation_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    transportation_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Which of the district's own systems Backpack Capture can bring in for a
    # family: My family (routers/family.py) explains homework and grades only
    # for a child whose district has one. genesis_url also goes to the
    # extension with each child's name (routers/students.py): it asks Chrome
    # for that one site. Set it only once the extension can read that
    # district's Genesis - a hosted one under another path
    # (parents.c3.genesisedu.net/<district>/...) is not where it looks
    # (/genesis/parents), so it would promise grades that never arrive.
    uses_google_classroom: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    genesis_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The state's own id for the district (NJ: the 4-digit NJDOE district code,
    # "0800" for Cherry Hill), which is what state budget and aid files are
    # keyed by. Names don't work for that: Monroe Township and Washington
    # Township each exist in several counties. Null for a private school.
    state_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class School(Base):
    """A real school. Public/shared data (like Student), not owned by one
    user. Absence-reporting fields drive the adaptive "report absence"
    button in the UI - whichever method the school's own materials specify
    (confirmed schools vary: some want a phone call, some want email to
    named staff - see CLAUDE.md)."""

    __tablename__ = "schools"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # URL-friendly, unique, derived from short_name/name at creation
    # (slugify() + a numeric suffix on collision) - lets a school's page be
    # shared as /schools/bret-harte-elementary instead of a bare UUID.
    # routers/schools.py resolves a path param against id OR slug, so
    # existing links/API calls using the id keep working unchanged.
    slug: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    # Auto-derived at creation (derive_school_short_name), user-editable
    # thereafter. Exists because "school" alone is useless once a guardian
    # has kids at more than one school - the calendar/content scope badge
    # shows this instead, with the generic institution-type suffix
    # ("Elementary School" etc) and district name dropped since they're
    # redundant. The derivation can't perfectly guess every school's
    # preferred short form (e.g. "Henry C. Beck Middle School" -> "Beck"
    # needs a manual override), so this is a starting point, not gospel.
    short_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    district_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("districts.id", ondelete="SET NULL"), nullable=True)
    # "elementary" | "middle" | "high" | "alternative" | "other" | null
    # (unknown yet) - determines which district-level resources (like lunch
    # menus) apply to this school.
    school_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    main_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # "email" | "phone" | "portal" | "other" | null (not yet known)
    absence_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    absence_emails: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    absence_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Only for absence_method="portal" - e.g. "Genesis". absence_portal_url
    # is resolved deterministically from a known-portal lookup table
    # (content_extractor.py), not trusted from the model directly, since a
    # newsletter naming a portal rarely also includes its actual login link.
    absence_portal_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    absence_portal_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Not populated for absence_method="portal" - a portal login flow's
    # click-by-click steps aren't worth surfacing once there's a direct link.
    absence_instructions: Mapped[str | None] = mapped_column(String, nullable=True)
    # Regular bell schedule as display strings ("8:45 AM"), plus the early
    # dismissal time - drive the "Open · 8:45–3:15" status pill on the Today
    # feed. Not scraped yet (varies per school site/handbook); admin-editable
    # via PATCH /schools/{id}.
    start_time: Mapped[str | None] = mapped_column(String(20), nullable=True)
    end_time: Mapped[str | None] = mapped_column(String(20), nullable=True)
    early_dismissal_time: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Start time on a delayed-opening day (both high schools: 9:30 AM, a
    # 2-hour delay; end time is unchanged).
    delayed_opening_time: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The full period-by-period table, for a live "what period is it right
    # now" view - the four day-level times above only cover start/end/
    # early-dismissal/delayed-opening as a whole, not each numbered
    # period's own start/end. Shape: {"regular": [...], "early_dismissal":
    # [...], "delayed_opening": [...]}, each a list of
    # {"name": "1"|"L1"|..., "start": "07:30", "end": "08:27"} in 24h
    # clock time (school-local, no date) - see services/bell_schedule.py.
    # Transcribed from each school's own published bell schedule PDF
    # (confirmed identical for East and West - see migration 0024), not
    # scraped; a school with no table on file here just has no current-
    # period feature, same as one with no start_time/end_time.
    bell_periods: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # External sports schedule (Cherry Hill's high schools publish game
    # schedules on ArbiterLive, keyed by an entityId - West 4058, East
    # 4057). A plain quick link; nothing is scraped from it. Labeled
    # "Sports & band" in the UI: the same ArbiterLive page carries the
    # marching band schedule too (confirmed by the user 2026-09-09).
    athletics_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # True when this school's ArbiterLive calendar is also where it publishes
    # its own events (Gateway: field trips, Financial Aid Night - /m/event/<id>
    # beside the /m/game/<id> games). Most schools' Arbiter events are team
    # business (open gyms, team dinners, tryouts), so events stay hidden with
    # the games unless the school is switched on. The same switch covers a
    # GoBound calendar's non-game events (Williamstown: dances, class trips,
    # ceremonies), which elsewhere are practices and facility bookings.
    arbiter_events_calendar: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")
    # ...and when those events are the whole district's, not this school's
    # (Audubon: one district calendar, kept on the high school's Arbiter account
    # because one account is cheaper than one per school). They are then stored
    # district-scoped, so every school in the district shows them.
    arbiter_events_district_wide: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")
    # School's own logo/seal image, discovered from its homepage header
    # (services/school_info.py) - hotlinked from Finalsite's CDN like every
    # other asset URL in this app (lunch menu PDFs, documents), not
    # downloaded and re-hosted. Used in the school picker and the school
    # switcher chips in the top ribbon.
    logo_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Disc the logo needs behind it to be visible in both themes: "none",
    # "light" or "dark" (services/logo_backing.py), NULL until classified.
    # school_info.scan fills it in and redoes it when logo_url changes; a
    # value set by hand via PATCH sticks until then.
    logo_backing: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # Auto-created (mirrors SmoreNewsletter/District) whenever website_url
    # is set - scans the school's own staff directory page.
    staff_roster_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Auto-created alongside staff_roster_job_id - looks for the parent/
    # student handbook (and future document types) on the school's own site,
    # falling back to already-extracted Smore content when the site has no
    # standalone handbook page (confirmed real: several schools distribute
    # theirs only via a newsletter/Google Doc link, never on the site itself).
    documents_scan_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Auto-created alongside the other website_url-triggered scans - fetches
    # address/main_phone from the school's own site footer.
    school_info_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Base page URL (no ?mm=/&yy= query params - the job appends those
    # itself for whichever month(s) it's checking) for a per-school page
    # that lists monthly PDFs: a themed "special events" calendar, a lunch
    # menu, sometimes a newsletter. Only ever set by hand for a school
    # confirmed to actually publish this way (Chesterbrook Academy is the
    # first, confirmed 2026-09-12) - most schools have no such page at all.
    special_events_calendar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    special_events_scan_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # High-school class-pages sources (see docs/HS_CLASS_PAGES_DESIGN.md).
    # Opt-in per school like special_events_calendar_url, not auto-derived
    # from website_url - a Google Sites activities microsite, a public
    # Google Calendar, and a Google Doc are each their own separate URL a
    # human has to go find and paste in, unlike the school's own Finalsite
    # site the other website_url-triggered scans assume.
    #
    # A school's own events calendar (.ics) - same shape as
    # District.ics_feeds but singular, since a school publishes at most one
    # of these (unlike a district's several grade-tier feeds). Tagged
    # source="school_ics" on the resulting SchoolContentItem rows and off
    # by default in the general calendar (too much club-meeting detail for
    # a district-wide view - see CalendarPage's "Show club & interest
    # meetings" toggle), always on within a class page.
    activities_calendar_ics_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    activities_calendar_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # A single running Google Doc, appended to daily (Cherry Hill East's
    # "Morning Announcements") - the richest source for same-day, lunch-
    # block-level student life detail (club meetings, game results,
    # same-day cancellations) that nothing else in the district publishes.
    # Scanned on a tighter cadence than the 12h public-source default (see
    # scheduler/jobs/hs_announcements_scan.py) because its content is
    # genuinely same-day.
    announcements_doc_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    announcements_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Watermark ("YYYY-MM-DD", the most recent day-block date header this
    # school's announcements doc has been parsed through) - the doc is one
    # running file appended to daily forever, so re-parsing it in full on
    # every scan means re-sending an ever-growing document to the model for
    # no gain: every block older than this has already been extracted and
    # doesn't change (see services/hs_announcements.py).
    announcements_last_parsed_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # A Google Sites (or similar) "class of 2027/2028/..." activities
    # microsite - the base/home page URL; the scan crawls its own nav to
    # find every sub-page (see services/hs_activities_site.py). Deliberately
    # not scraper-fetched: Google Sites server-renders, so a plain httpx
    # GET gets everything, keeping these ~20 page fetches off the 12h
    # burst's shared Chromium.
    activities_site_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    activities_site_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # A school's own year-at-a-glance events calendar published as a Google
    # Doc (Cherry Hill West embeds one on its activities site - its only
    # published source of school-wide events). Parsed deterministically by
    # services/school_events_doc.py; unlike the three sources above, its
    # items are school-wide and show on the school page and /calendar.
    events_doc_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    events_doc_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Apptegy (Thrillshare) org id for this building - a different CMS from
    # the Finalsite one every other scraper assumes (Collingswood, Oaklyn,
    # Woodlynne). Set only for schools on that platform; staff_roster_scan.py
    # branches on it instead of scraping website_url, and a district's
    # ics_feeds entry can carry the same id (see IcsFeed.apptegy_org_id) to
    # pull that building's calendar the same way.
    apptegy_org_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Set once athletics_url is a real ArbiterLive team page and the
    # scheduled games-calendar scan has been created for it - most schools'
    # athletics_url is just a plain outbound link with nothing to scan.
    athletics_calendar_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # The PTA's Givebacks org shortname (the <shortname>.givebacks.com
    # subdomain) - confirmed one org per school in every case seen, unlike
    # SmoreNewsletter which allows several per school. Only ever set once a
    # shortname has been verified to actually be this school's own PTA
    # (services/givebacks.py:verified_match) - a wrong PTA's events showing
    # up on the wrong school's page is worse than none.
    givebacks_shortname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    givebacks_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    # Hash of the "Contact Us" page text the contact-page:* staff rows were
    # read from (services/contact_page.py). The roster scan skips its model
    # call while the page still hashes the same.
    contact_page_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Geocoded once from `address` (services/weather.py:ensure_location) and
    # reset whenever the address changes. nws_grid is the NWS forecast office
    # + gridpoint ("PHI/54,79") - stable for a location, so the two-step
    # points lookup runs once, and nearby schools share one cached forecast.
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    nws_grid: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # FD MealPlanner (fdmealplanner.com) menu location as
    # "tenant/account/location" - Haddon Township's lunch vendor. Found once
    # through the site's own org search (which needs its anonymous token);
    # the recurring menu fetch doesn't (services/fdmealplanner.py).
    fdmealplanner_location: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Health-e Pro (menus.healthepro.com) menu site as "org/site" - Maple
    # Shade's lunch vendor, read from the vendor's public JSON API
    # (services/healthepro.py).
    healthepro_location: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Aramark MySchoolPlate menu location as "tenant/location-key" - Camden
    # City's lunch vendor, read from its public GraphQL API (services/myschoolplate.py).
    myschoolplate_location: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Nutrislice menu location as "district/school-slug" - Cinnaminson's lunch
    # vendor, read from its public JSON API (services/nutrislice.py).
    nutrislice_location: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # A Presence-hosted school page whose Documents widget holds the monthly
    # menu files (PDF or picture) - Somerdale Park. services/presence_documents.py.
    presence_menu_page_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # A staff directory published as a document, not a page: a PDF table, a Google Slides deck or a published Google Sheet (services/staff_roster.py:fetch_directory_document).
    staff_directory_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # A school's weekly student bulletin published as one Google Doc that is
    # rewritten in place (Marlton Middle). bulletin_content_hash lets a scan
    # skip the model call when the doc hasn't changed. services/student_bulletin.py.
    bulletin_doc_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    bulletin_doc_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    bulletin_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fdmealplanner_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    healthepro_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    myschoolplate_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    nutrislice_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    presence_menu_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class SchoolClassYear(Base):
    """One graduating class at a HIGH SCHOOL - the entity a class page
    (/schools/{slug}/class-of-{grad_year}) renders. See
    docs/HS_CLASS_PAGES_DESIGN.md for the full design.

    Rows are provisioned lazily (GET /schools/{id}/class-years creates the
    four in-progress classes - current freshmen through seniors - the
    first time they're asked for), never by an admin form: the interesting
    per-class facts (advisors, Instagram) come out of
    services/hs_activities_site.py's own extraction, not hand entry."""

    __tablename__ = "school_class_years"
    __table_args__ = (UniqueConstraint("school_id", "grad_year", name="uq_school_class_year"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    school_id: Mapped[str] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    grad_year: Mapped[int] = mapped_column(Integer, nullable=False)
    # "Seniors" / "Juniors" / ... - derived from grad_year vs. the current
    # academic year at read time by default; stored only when an admin
    # overrides it (e.g. a school that labels itself differently).
    label: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Resolved against the existing StaffMember directory by normalized
    # name, same as SchoolContentItem.staff_member_id - an ambiguous match
    # resolves to none, never a guess. Two lists: East's own activities
    # site names a "Grade Level Principal" and separate class "Advisors"
    # as distinct roles, and a class routinely has more than one of each.
    grade_level_principal_staff_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    advisor_staff_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    instagram_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The specific activities-site sub-page this class's own facts were
    # extracted from (e.g. .../class-of-2027) - provenance, and lets a
    # human spot-check against the real source.
    source_page_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ClassPayment(Base):
    """One step in a graduating class's payment ladder (the senior trip is
    the confirmed real case: four optional deposits over three years, then
    three official ones). A sidecar next to SchoolContentItem the same way
    LunchMenuItem sits next to category='lunch_menu' - a deadline row with
    a title can't answer "how much do I still owe" or "which methods are
    accepted this window", and East's own materials describe a real
    payment method/window/refundability per step that a generic deadline
    would lose.

    amount_cents is nullable and that's load-bearing, following the same
    rule as ChildWorkItem.points_possible and late_credit(): "unknown" must
    stay distinguishable from "known to be zero" - a future class's ladder
    is routinely entirely TBD ("Amount TBD in Spring of 2027") and showing
    $0 there would be a lie."""

    __tablename__ = "class_payments"
    __table_args__ = (UniqueConstraint("school_class_year_id", "sequence", name="uq_class_payment_sequence"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    school_class_year_id: Mapped[str] = mapped_column(String(36), ForeignKey("school_class_years.id", ondelete="CASCADE"), nullable=False, index=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)  # display order, 1-based
    # "optional" | "official" - East's own vocabulary: optional deposits
    # (freshman spring through junior fall) are PaySchools-only and
    # refundable; official ones (junior spring, senior fall, senior
    # November) also take cash/check and are the ones that actually commit
    # the seat.
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)  # e.g. "Optional Deposit #3"
    amount_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    window_opens_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    window_closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # e.g. ["payschools_ach", "payschools_card", "cash", "check"] - which
    # of these are accepted THIS window (East's own real constraint: the
    # four optional deposits are PaySchools-only; only the three official
    # ones ever take cash/check).
    methods: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # The exact PaySchools line-item name, so a family can find the right
    # one in a list of near-identical entries (e.g. "EAST - Senior Trip
    # 2027 - Optional Deposit #4").
    payschools_item_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    refundable_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ClassPaymentTick(Base):
    """One guardian's own record of "I've made this payment" - keyed on
    user_id, deliberately never student_id, same reasoning as
    CourseDisplayPreference: a Student row is shared across every linked
    guardian, and one parent's tracking of what THEY'VE paid must not leak
    to (or be overwritten by) another guardian of the same kid, nor imply
    anything about whether the school has actually received it. This is a
    personal checklist over the canonical ClassPayment ladder, not a
    payment record - schoolz never touches PaySchools."""

    __tablename__ = "class_payment_ticks"
    __table_args__ = (UniqueConstraint("user_id", "class_payment_id", name="uq_class_payment_tick"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    class_payment_id: Mapped[str] = mapped_column(String(36), ForeignKey("class_payments.id", ondelete="CASCADE"), nullable=False, index=True)
    ticked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class LunchMenu(Base):
    """A parsed menu, either district-wide (district_id+school_type set,
    school_id null - one PDF covers every school of that type, looked up
    by School.district_id+school_type so a parent never has to think about
    the fact that it's shared) or school-specific (school_id set, the
    others null - a single school's own newsletter-embedded menu, e.g. a
    private preschool with no district PDF pipeline at all). Mirrors
    SchoolContentItem's scope="district"/"school" split, just without a
    shared `scope` column since the two id columns already disambiguate.

    District-wide rows are keyed on source_pdf_url for dedup: districts
    publish a new PDF each month rather than editing one in place, so a
    changed URL means a new menu to parse, not an edit to the old one.
    School-specific rows reuse source_pdf_url for the source flyer's image
    URL instead, same dedup idea."""

    __tablename__ = "lunch_menus"
    __table_args__ = (
        UniqueConstraint("district_id", "school_type", "meal_type", "source_pdf_url", name="uq_lunch_menu_source"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    district_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("districts.id", ondelete="CASCADE"), nullable=True)
    school_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=True)
    school_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # "breakfast" | "lunch"
    meal_type: Mapped[str] = mapped_column(String(20), nullable=False)
    period_label: Mapped[str] = mapped_column(String(50), nullable=False)  # e.g. "September 2026"
    source_pdf_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    parsed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class LunchMenuItem(Base):
    __tablename__ = "lunch_menu_items"
    __table_args__ = (UniqueConstraint("lunch_menu_id", "menu_date", name="uq_lunch_menu_item_date"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    lunch_menu_id: Mapped[str] = mapped_column(String(36), ForeignKey("lunch_menus.id", ondelete="CASCADE"), nullable=False, index=True)
    menu_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)

    @validates("description", "notes")
    def _fit_column(self, _key: str, value: str | None) -> str | None:
        """Nine scans write these, and one over-long day failed a whole run
        (a lunch menu read out of Springfield Township's newsletter,
        2026-11-30). A day past the column is cut, marked with an ellipsis,
        rather than failing the scan."""
        if value is not None and len(value) > 500:
            return value[:499] + "…"
        return value


class StaffMember(Base):
    """One row per staff directory entry on a school's own Finalsite site
    (`/contact-us`, paginated via `?const_page=N`). `source_constituent_id`
    is Finalsite's own stable id for that person on that site
    (`data-constituent-id` in the HTML) - used for re-scan dedup instead of
    name matching, since names can have minor formatting differences across
    scans but the constituent id doesn't change.

    This is what lets a "person" mention parsed from a newsletter (see
    SchoolContentItem.staff_member_id) resolve to a real record instead of
    floating free text."""

    __tablename__ = "staff_members"
    __table_args__ = (UniqueConstraint("school_id", "source_constituent_id", name="uq_staff_member_school_constituent"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    school_id: Mapped[str] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    source_constituent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Directory "Titles:" field. Genuinely absent for many real entries -
    # left null, not an empty string, when the source has no titles block.
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Deterministic keyword classification of `title` (services/staff_roles.py):
    # "principal" | "assistant_principal" | "nurse" | "counselor" | "secretary"
    # | "sacc" | "social_worker" | "psychologist" | null. Drives the
    # parent-facing "who to contact" grid; recomputed on every roster scan.
    role: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    department: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SchoolContentItem(Base):
    """One piece of structured content extracted from a school's newsletter
    content (Smore blocks, eventually other sources). Deliberately one
    polymorphic table across all categories rather than N tables - the
    category list itself is expected to evolve as real newsletters get
    processed, and a shared shape keeps the calendar/summary/list queries
    simple (see backend/services/content_extractor.py for the extraction
    prompt and category definitions).

    Per explicit product decision: `policy_change` and `procedure` rows are
    only ever created when the source text itself flagged something as new
    or changed - baseline unchanging policy text is never extracted.

    Scoping (added for calendar filtering - a parent's calendar should show
    district-wide info + their own kids' schools, not every school in the
    system): `scope="school"` items belong to exactly one `School`
    (`school_id` set, `district_id` null). `scope="district"` items belong
    to a `District` instead (`district_id` set, `school_id` null) - these
    are things like holiday closures that every school in the district
    reports independently in their own newsletter; extraction dedupes them
    to one row per (district, category, date) rather than one per school."""

    __tablename__ = "school_content_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # "school" | "district" - exactly one of school_id/district_id is set,
    # matching this. Enforced in application code (services/content_extractor.py),
    # not a DB constraint.
    scope: Mapped[str] = mapped_column(String(10), default="school", nullable=False)
    school_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=True, index=True)
    district_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("districts.id", ondelete="CASCADE"), nullable=True, index=True)
    newsletter_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("smore_newsletters.id", ondelete="SET NULL"), nullable=True)
    source_block_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("smore_blocks.id", ondelete="SET NULL"), nullable=True)
    # "newsletter" (default, from content_extractor.py) | "ics_feed" (from
    # services/district_calendar.py) | "school_ics" (from
    # services/hs_class_calendar.py - a school's OWN calendar feed, as
    # opposed to the district's; kept a distinct value rather than reusing
    # "ics_feed" specifically so the frontend can default these off in the
    # general calendar - a school activities feed runs to dozens of club
    # interest meetings, which is exactly the "too much detail for the
    # district view" case a per-class page exists to absorb instead) |
    # "hs_announcements" (from services/hs_announcements.py) |
    # "hs_activities_site" (from services/hs_activities_site.py) |
    # "school_events_doc" (from services/school_events_doc.py) |
    # "local_events" (a local_events source tagged with RawEvent.school_slug -
    # e.g. a school's own Ludus theatre page - dual-written by
    # local_events/school_sync.py alongside the normal local_events row) |
    # "community" (a reviewer published it from a community submission -
    # routers/community_submissions.py; external_uid is
    # "submission:<draft id>").
    # external_uid is the iCal UID for ics_feed/school_ics rows - lets a
    # re-scan update an existing row in place instead of creating a
    # duplicate, and also lets the ics scan claim an already-newsletter-
    # extracted row for the same district/category/date (e.g. "Labor Day"
    # reported independently by both a school's own newsletter and the
    # district calendar feed) rather than doubling it.
    source: Mapped[str] = mapped_column(String(20), default="newsletter", nullable=False)
    external_uid: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    # Restricts a scope="district" item to specific School.school_type
    # values (e.g. an elementary-only specials rotation calendar, or
    # marking-period/report-card dates that differ by grade tier) - null
    # means it applies district-wide regardless of school type, same as
    # before this column existed. Deliberately a filter on top of
    # scope="district" rather than creating one scope="school" row per
    # matching school - the data itself (e.g. 180 rotation-day entries) is
    # genuinely shared/identical across every school of that type, not
    # school-specific content that happens to repeat.
    applies_to_school_types: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # Restricts an item to specific graduating class years at a HIGH SCHOOL
    # (e.g. [2028, 2029] for "sophomores and juniors only" picture day) -
    # the exact same nullable-means-everyone shape as
    # applies_to_school_types, a filter on top of the row rather than one
    # duplicated row per class. A list, not a scalar single year: real
    # cases are routinely multi-class ("open to 10th through 12th graders"),
    # and collapsing that to "all" would throw away the one thing that
    # makes the item worth showing. Set by services/hs_activities_site.py
    # from the source page's own URL (a class-of-2027 sub-page sets [2027]
    # deterministically, before any model sees the text), by
    # services/hs_announcements.py and services/content_extractor.py (a
    # newsletter) from an item's stated audience ("ALL FRESHMEN", "Senior
    # Portraits"), and, for any source that left it null, at save from a
    # title naming the class (_grad_years_from_title below). See
    # docs/HS_CLASS_PAGES_DESIGN.md.
    applies_to_grad_years: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    # "event" | "deadline" | "initiative" | "reminder" | "policy_change" |
    # "procedure" | "program" | "busing" | "funding" | "volunteer" |
    # "org_club" | "merch_ad" | "pta" | "person" | "lunch_menu" |
    # "marking_period" (report card/interim/marking-period-end dates - not
    # a "deadline" a parent has to act on, so kept distinct: see
    # services/marking_period.py and the frontend's ItemTag "grading" badge)
    category: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    # Used by "event"/"deadline"/"initiative" (a range: start+end both set).
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_all_day: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    link_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # "person" category only.
    person_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    person_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Resolved match against StaffMember (by normalized name, same school) -
    # ties a newsletter mention back to a real staff record. Nullable: the
    # mentioned person may not be in the roster (a parent, a vendor, etc)
    # or the roster may not have been scanned yet.
    staff_member_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("staff_members.id", ondelete="SET NULL"), nullable=True)
    # Verbatim-ish quote from the source, for provenance/spot-checking.
    source_excerpt: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    # Correction handling: block-level dedup is exact-text (a typo fix hashes
    # differently and would otherwise look like a brand-new item - e.g. two
    # near-duplicate calendar entries for one event with a corrected date).
    # Extraction is given the school's current items as context and can mark
    # a new item as superseding an old one (same event, corrected details)
    # instead of creating a confusing duplicate. Superseded items are kept
    # (not deleted) but excluded from default calendar/summary views.
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    superseded_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("school_content_items.id"), nullable=True)


@event.listens_for(SchoolContentItem, "before_insert")
@event.listens_for(SchoolContentItem, "before_update")
def _grad_years_from_title(mapper, connection, target: SchoolContentItem) -> None:
    """A high-school item whose title names its class ("Class of 2028 Movie
    Night", "2027 Senior Trip") is that class's, whichever source wrote it:
    newsletters, school and district calendar feeds and the rest never said,
    so every class's trips and meetings reached every family as whole-school
    news. Here, at save, rather than in each source, so a new source can't
    forget. Fills only a null: a source that set years itself (a class page's
    URL, an announcement's stated audience) knows better.

    High schools only: a "Class of 2027" at an elementary school is not a
    high-school class. A district item counts unless it is limited to other
    school types."""
    if target.applies_to_grad_years is not None:
        return
    # services imports this module, so this one can't be imported at load time.
    from services.class_years import grad_years_in_title

    years = grad_years_in_title(target.title, target.start_date)
    if not years:
        return
    if target.school_id:
        if connection.execute(select(School.school_type).where(School.id == target.school_id)).scalar() != "high":
            return
    elif target.applies_to_school_types and "high" not in target.applies_to_school_types:
        return
    target.applies_to_grad_years = years


class ContentTranslation(Base):
    """A machine translation of one SchoolContentItem's title/description
    (services/content_translation.py). Made once, on first demand in that
    language, and shared by every visitor - the same "extract once, share
    with all" rule as the items themselves. `source_hash` is the hash of the
    English title+description it was made from: an item whose text was later
    edited (or superseded in place) no longer matches and is retranslated."""

    __tablename__ = "content_translations"
    __table_args__ = (
        UniqueConstraint("item_id", "lang", name="uq_content_translations_item_lang"),
        # _reuse_by_hash's lookup; without it every lookup read the whole table.
        Index("ix_content_translations_lang_source_hash", "lang", "source_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("school_content_items.id", ondelete="CASCADE"), nullable=False)
    lang: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(String(600), nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(60), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SmoreNewsletter(Base):
    """A hosted newsletter page (Smore, or similar) tracked for repeated
    scanning. Public/shared data (like Student), not owned by one user -
    `created_by_user_id` is just provenance. Reachable two ways: a guardian
    registers one directly (e.g. Bret Harte's weekly Smore URL) for its own
    recurring scan, or the `school_email` processor auto-creates one when it
    finds a newsletter link in a captured email (see school_email.py)."""

    __tablename__ = "smore_newsletters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    url: Mapped[str] = mapped_column(String(1000), unique=True, nullable=False)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    school_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("schools.id", ondelete="SET NULL"), nullable=True)
    # For a newsletter that isn't any one school's - a district-wide
    # publication (confirmed real: Cherry Hill's own "CHPS Weekly", first
    # tracked 2026-09-11). Without this, content_extractor.py had nowhere
    # to attach a district-wide newsletter's items at all: scope="school"
    # items need a school_id and scope="district" items need a district_id
    # resolved from *a* school's own district_id - neither existed when
    # school_id was null, so every item silently became orphaned (created
    # with school_id=None, district_id=None, invisible everywhere).
    # Ordinarily exactly one of school_id/district_id is set, matching
    # SchoolContentItem's scope split - not enforced by a DB constraint.
    district_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("districts.id", ondelete="SET NULL"), nullable=True)
    # "smore" (default) | "smore_archive" | "virtual_backpack" | "ptboard" |
    # "page_flyers" - which scan job kind and parser this row's `url` is scanned with.
    # "page_flyers": a page that is a stack of flyer images (a PTA's
    # "Current Happenings"), each read by vision (services/page_flyers_parser.py).
    # "ptboard": a PTBoard (ptboard.com) PTA site's home page
    # (services/ptboard_parser.py) - public, no login, forms/announcements/
    # signups/campaigns all land in one feed the same way Smore blocks do.
    # "smore_archive": `url` is the SCHOOL'S OWN "newsletter archive" page
    # (confirmed real: Cherry Hill's Cooper and Clara Barton elementaries),
    # not an issue - a fixed issue link goes dead the moment a newer one is
    # published, so smore_scan.py resolves the current issue from this page
    # fresh on every scan instead (services/smore_parser.py:discover_current_issue_url).
    # "virtual_backpack": Audubon's flyer/event bulletin board
    # (services/backpack_parser.py) - not a Smore issue at all but reuses
    # the exact same newsletter/block/extraction machinery, since the
    # docstring above already anticipated "or similar" pages.
    source_type: Mapped[str] = mapped_column(String(20), default="smore", nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    scheduled_job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), nullable=True)
    last_scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Topical summary of the latest extraction pass - shown at the top of
    # the school page. Regenerated each time new blocks are extracted.
    latest_summary: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SmoreBlock(Base):
    """One content block from a parsed newsletter page, keyed so re-scanning
    the same (still-live) URL only inserts genuinely new content - Smore
    pages get edited in place week to week, not replaced with a new URL.

    Image blocks carry no text on their own - `pending_vision_extraction`
    flags them for a follow-up Claude-vision pass (not run synchronously;
    needs ANTHROPIC_API_KEY, not yet configured for schoolz)."""

    __tablename__ = "smore_blocks"
    __table_args__ = (UniqueConstraint("newsletter_id", "content_hash", name="uq_smore_block_newsletter_hash"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    newsletter_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("smore_newsletters.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # "text" | "image" | "link"
    block_type: Mapped[str] = mapped_column(String(20), nullable=False)
    text_content: Mapped[str | None] = mapped_column(String, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    link_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # sha256 of (block_type, text_content/image_url/link_url) - the dedup key.
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    pending_vision_extraction: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    vision_extracted_text: Mapped[str | None] = mapped_column(String, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class GivebacksBlock(Base):
    """One content block from a PTA's Givebacks page (givebacks.com) -
    deliberately parallel to SmoreBlock, but keyed by (school_id, page_path)
    rather than a single newsletter_id: one PTA's site has several pages
    (no fixed naming - "UpcomingEvents", "/calendar", "/meetings" all seen
    for real), not one recurring issue, so every page is crawled and kept
    dedup'd against its own history independently.

    image_url is null for a block whose image came from the older Givebacks
    page-builder format, which embeds the image as a `data:` URI directly
    in the HTML rather than a real hosted URL (confirmed real: Thomas
    Sharp's "Events and Opportunities" page) - there's no fetchable URL to
    store. The newer block-tree builder format always uses a real S3 URL
    (confirmed real: Bret Harte's page), same as Smore, and populates this
    normally."""

    __tablename__ = "givebacks_blocks"
    __table_args__ = (UniqueConstraint("school_id", "page_path", "content_hash", name="uq_givebacks_block_school_page_hash"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    school_id: Mapped[str] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    page_path: Mapped[str] = mapped_column(String(500), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # "text" | "image" | "link"
    block_type: Mapped[str] = mapped_column(String(20), nullable=False)
    text_content: Mapped[str | None] = mapped_column(String, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    link_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    pending_vision_extraction: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    vision_extracted_text: Mapped[str | None] = mapped_column(String, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SchoolDocument(Base):
    """A discoverable reference document for a school - parent/student
    handbooks to start, extensible to other document types later. Shared/
    public like School itself.

    Discovery is heterogeneous (unlike LunchMenu's one reliable PDF-naming
    pattern): some schools link a handbook page directly from their own
    site nav, others only ever mention it inside a Smore newsletter (as a
    Google Doc link, confirmed real for one school) - `source` records
    which path found it. `academic_year` is parsed out of the title/link
    text when present (e.g. "2026-2027") specifically so a newer year can
    be preferred over a stale one - confirmed real case: one school's own
    site nav links a page still labeled "2023-2024" while its current
    newsletter links a "2026-2027" version instead."""

    __tablename__ = "school_documents"
    __table_args__ = (UniqueConstraint("school_id", "doc_type", "url", name="uq_school_document_url"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    school_id: Mapped[str] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    # "handbook" for now - extensible to other document types later.
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    # e.g. "2026-2027" - null when no year could be parsed out of the title/link text.
    academic_year: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # "website" | "newsletter"
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    # False once a newer-year document of the same doc_type is found for
    # this school - kept (not deleted) for history, excluded from default views.
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Set by an admin when the scan picked up the wrong file (Yorkship's
    # anti-bullying PDF as its handbook, Gateway's Chromebook handbook). The
    # row stays so the scan, which keys on (doc_type, url), keeps finding it
    # and keeps it out: a dismissed document is never current.
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Check(Base):
    """One question a person has to answer by looking: which menu on a
    vendor's site is this school's, where a handbook went. A scan, an agent
    or an admin opens it; someone with `checks.manage` answers it.

    An answer writes only the field its kind names (services/checks.py), and
    only after the app has tested it. `before`/`after` hold that field's
    value either side of the write, so an answer can be undone: a school edit
    keeps no history of its own. `evidence` is what the test showed the
    person when they confirmed."""

    __tablename__ = "checks"
    __table_args__ = (Index("ix_checks_status_created", "status", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    school_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=True, index=True)
    # open | waiting (answered, needs an admin's approval) | applied | cant_find | closed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", server_default="open")
    # From whoever opened it: what was tried, where to look.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The issue that tracks it, when there is one.
    issue_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    answer: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    answer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    answered_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class SaccProgram(Base):
    """School-Age Child Care (before/after-school care) info for one school
    - only exists for schools that actually host it. Confirmed real
    (Cherry Hill Public Schools): SACC is a single district-run program
    identical in hours/policy across every elementary school (K-5 only -
    Malberg, the district's Early Childhood Center, doesn't have it, and
    neither do any middle/high schools), but each school site has its own
    phone number, which is the number a parent actually needs when running
    late or checking on their kid - so this is modeled per-school even
    though most fields are the same district-wide text for every row.

    Deliberately NOT auto-scanned on a recurring job like SmoreNewsletter/
    LunchMenu - the source is one shared, slow-changing family handbook
    Google Doc plus a per-school phone directory page, not something that
    republishes on a predictable schedule the way a monthly newsletter
    does. Populated by a one-off admin script instead; re-run by hand if
    the handbook's hours/policy text changes."""

    __tablename__ = "sacc_programs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    school_id: Mapped[str] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, unique=True)
    am_hours: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pm_hours: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # This school's own SACC site phone - who to call to reach the site
    # directly (e.g. running late, day-of questions). Distinct from
    # absence_phone, which is the district SACC office's shared number.
    site_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    absence_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    absence_form_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    late_pickup_policy: Mapped[str | None] = mapped_column(String, nullable=True)
    pickup_change_procedure: Mapped[str | None] = mapped_column(String, nullable=True)
    closures_notes: Mapped[str | None] = mapped_column(String, nullable=True)
    handbook_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class DistrictTransportation(Base):
    """The district transportation department, one row per district -
    the bus answers a parent needs across every school (confirmed real
    for Cherry Hill: one central office at Malberg runs ~665 routes for
    all 19 schools, so none of this is per-school except which late-bus
    contractor serves a given middle/high school, resolved at read time
    from `late_bus_contractors` - see services/transportation.py).

    Kept fresh by `transportation.scan` on the normal 12h public-source
    cadence: the source pages are static policy/contact pages with no
    realtime delay feed (checked - the district's site has no alert
    module at all; delays go out as automated messages via Genesis),
    so there's nothing to gain from polling faster."""

    __tablename__ = "district_transportation"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    district_id: Mapped[str] = mapped_column(String(36), ForeignKey("districts.id", ondelete="CASCADE"), nullable=False, unique=True)
    office_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    office_fax: Mapped[str | None] = mapped_column(String(50), nullable=True)
    office_hours: Mapped[str | None] = mapped_column(String(200), nullable=True)
    office_address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The office's own address: its mailbox, or the one the page says to email (Voorhees, Eastern Regional).
    office_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    # [{"name", "title", "email"}]
    contacts: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    delay_policy: Mapped[str | None] = mapped_column(String, nullable=True)
    late_bus_policy: Mapped[str | None] = mapped_column(String, nullable=True)
    # [{"name", "phone", "routes": {"BECK": ["BLR-1", ...], ...}}] - keyed
    # by the page's own all-caps school word, matched against School.name
    # / short_name at read time (late_bus_for_school).
    late_bus_contractors: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    bus_stop_change_procedure: Mapped[str | None] = mapped_column(String, nullable=True)
    bus_stop_change_deadline: Mapped[str | None] = mapped_column(String, nullable=True)
    bus_stop_change_form_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    lost_items_policy: Mapped[str | None] = mapped_column(String, nullable=True)
    # The district's own words when its daily buses are someone else's: a
    # county vocational school's students ride their home district's buses
    # (Camden County Technical). Set, the page has no office of its own to call.
    daily_buses_note: Mapped[str | None] = mapped_column(String, nullable=True)
    main_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    late_bus_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    guidelines_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    lost_items_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    closing_info_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class StateDistrict(Base):
    """A school district as the state lists it: every district that files a
    budget, not only the ones we track (those are `District`s, joined on
    `state` + `state_code`). Exists for the /budgets pages, so `slug` is a
    permalink: set when the row is created and never regenerated."""

    __tablename__ = "state_districts"
    __table_args__ = (
        UniqueConstraint("state", "state_code", name="uq_state_districts_code"),
        UniqueConstraint("slug", name="uq_state_districts_slug"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    state: Mapped[str] = mapped_column(String(2), default="NJ", server_default="NJ", nullable=False)
    state_code: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    county: Mapped[str | None] = mapped_column(String(100), nullable=True)
    slug: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class DistrictBudget(Base):
    """One budget year of a district's figures from the state's own files, for
    the /budgets pages and the school page's budget section. Imported (POST
    /admin/budget/import) from a file built at a pinned commit of the NJ
    school-funding audit (scripts/build_budget_facts.py), never fetched at
    request time, and every figure carries the state document it came from.
    Every row has a `state_district_id`; `district_id` is set too when we
    track the district (rows imported before 0133 have only that).

    `statements` are only the district's own words: short verbatim quotes from
    its budget documents, each with its link and date, for districts whose
    audit profile is well supported. Never a news article's text, and never a
    named person - the audit's own wording and labels stay out of it, since a
    label reads as a verdict on the district."""

    __tablename__ = "district_budgets"
    __table_args__ = (
        UniqueConstraint("district_id", "budget_year", name="uq_district_budgets_year"),
        UniqueConstraint("state_district_id", "budget_year", name="uq_district_budgets_state_year"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    state_district_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("state_districts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    district_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("districts.id", ondelete="CASCADE"), nullable=True, index=True)
    budget_year: Mapped[str] = mapped_column(String(7), nullable=False)  # "2026-27"
    # False where the audit leaves the district out of comparisons (a services
    # commission, aid outside the formula, a tiny benefits line): it gets a
    # page but doesn't count toward the county and state medians.
    comparable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Whole dollars. The prior year is the state's *revised* figure for it
    # unless prior_basis says "original" (the revised one wasn't filed).
    benefits_prior: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    benefits_budget: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    prior_basis: Mapped[str] = mapped_column(String(20), default="revised", server_default="revised", nullable=False)
    formula_aid_change: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    levy_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    fund_balance_prior: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fund_balance_budget: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Total tax levy, and day-to-day spending other than benefits (the rest of
    # general current expense).
    levy_prior: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    levy_budget: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    other_spending_prior: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    other_spending_budget: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    budget_report_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    aid_source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Audited health costs, two fiscal years: {"from": {"year", "amount", "url"}, "to": {...}}
    health_costs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # {"students_per_teacher": {"from": {"year", "value"}, "to": {...}} | None,
    #  "median_teacher_salary": {"year", "amount"} | None, "url"}
    staffing: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Both years from the state's aid files: {"k12": {"start", "end"},
    #  "categories": [{"key", "start", "end"}], "limit_pct": -3.0 | 6.0 | None,
    #  "preschool": {"start", "end"} | None}. Only where the audit uses the formula figure.
    state_aid: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # The federal special education grant (IDEA Part B, ages 3 to 21), both years:
    # {"start", "end", "private_school_share", "preliminary"}
    idea_grant: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # [{"topic", "quote", "source", "url", "date"}]
    statements: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    source_commit: Mapped[str] = mapped_column(String(40), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class CommunitySubmission(Base):
    """A flier/newsletter link submitted by anyone (no account needed) for
    an admin to review and, if it's real and useful, add to the tracked
    sources by hand via the existing /smore or school-documents flows.

    This is deliberately just an inbox, not automation - the whole point
    per the user's own framing is "so I can curate and validate the
    extractions" before anything from an anonymous submitter feeds the
    shared/public content pipeline. There's no asset-storage pattern
    elsewhere in this app (every other image/PDF is hotlinked from the
    source site's own CDN) - a submitted file has no such CDN, so its
    bytes are stored directly here (capped at 15MB in the router) rather
    than standing up a new object-storage integration for what should be
    low-volume community traffic.
    """

    __tablename__ = "community_submissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # "link" | "file"
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    description: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    submitter_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    submitter_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    school_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("schools.id", ondelete="SET NULL"), nullable=True)
    district_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("districts.id", ondelete="SET NULL"), nullable=True
    )
    # "pending" | "approved" | "rejected"
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    admin_notes: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When "Read this flyer" last ran. Distinguishes "never read" from
    # "read, and nothing dated was on it".
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SubmissionAttempt(Base):
    """Who sent each POST /submissions, accepted or not.

    The upload form is the one place a stranger can put a file on this
    server, so unlike the survey (which keeps only a scrambled address) this
    keeps the real IP: if someone uploads something illegal, the record has
    to be usable in a report. It is its own table rather than columns on
    CommunitySubmission so that deleting the submission - which is exactly
    what happens to a bad upload - leaves the trail, and so refused attempts
    (failed bot check, rate limited, not an image/PDF) are kept too. The
    same rows are what the per-IP rate limit counts.
    """

    __tablename__ = "submission_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("community_submissions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # "accepted" | "honeypot" | "rate_limited" | "bot_check_failed" |
    # "bot_check_unavailable" | "invalid" | "too_large" | "bad_file_type"
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True, index=True)
    # The whole X-Forwarded-For chain as received: `ip` is the hop the edge
    # vouches for, the rest is whatever the client claimed before it.
    forwarded_for: Mapped[str | None] = mapped_column(String(500), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(400), nullable=True)
    accept_language: Mapped[str | None] = mapped_column(String(200), nullable=True)
    referer: Mapped[str | None] = mapped_column(String(500), nullable=True)
    origin: Mapped[str | None] = mapped_column(String(200), nullable=True)
    edge_region: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Set when the sender happened to be signed in.
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Copies, so they outlive the submission row.
    submitter_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    submitter_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # What the browser said the file was, and what its bytes say it is.
    file_declared_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    file_detected_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The bot check's own answer (hostname, challenge time, error codes).
    bot_check: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)


class CommunitySubmissionItem(Base):
    """One calendar item proposed from a submission, held as a draft until a
    reviewer publishes it (routers/community_submissions.py).

    A draft is never public. Publishing copies it into a SchoolContentItem
    (`source="community"`) and records that row in `content_item_id` - the
    draft is "published" exactly while that pointer is set, so unpublishing
    or the content row disappearing puts it back to a plain draft.

    Dates are kept as the local wall-clock string a person reads off the
    flyer ("2026-10-14" or "2026-10-14T17:00:00"), not a datetime: a draft
    may have no date at all, and the reviewer edits what they see.
    `stated_weekday` is the weekday the flyer itself printed beside the date,
    kept so a mismatch can be checked in code instead of trusted to a model.
    """

    __tablename__ = "community_submission_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("community_submissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # "model" (read off the upload) | "manual" (typed by the reviewer)
    origin: Mapped[str] = mapped_column(String(10), default="manual", nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    category: Mapped[str] = mapped_column(String(30), default="event", nullable=False)
    # "school" | "district" - same meaning as SchoolContentItem.scope - or
    # "local": a community event for /local, not tied to any school.
    scope: Mapped[str] = mapped_column(String(10), default="school", nullable=False)
    # Only read for scope "local".
    venue_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    venue_address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Tags added by hand on top of the ones inferred from the text.
    local_categories: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    start_local: Mapped[str | None] = mapped_column(String(19), nullable=True)
    end_local: Mapped[str | None] = mapped_column(String(19), nullable=True)
    stated_weekday: Mapped[str | None] = mapped_column(String(10), nullable=True)
    tentative: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # What the reader wants a human to double-check: a handwritten
    # correction (printed value and corrected value), the page disagreeing
    # with itself.
    reader_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    source_excerpt: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # An existing calendar item this one should retire when published.
    replaces_item_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("school_content_items.id", ondelete="SET NULL"), nullable=True
    )
    content_item_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("school_content_items.id", ondelete="SET NULL"), nullable=True
    )
    # The published LocalEvent, for a local-scope draft. A draft is published
    # while either pointer is set.
    local_event_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("local_events.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class StudentSpecial(Base):
    """What a child has on one rotation day - an elementary "special" (Art,
    PE, Music, Computers). Entered by a guardian or the student; never
    imported, since specials appear nowhere in the Genesis pages captured.

    Keyed per student, not per account like CourseDisplayPreference: it's a
    fact about the child, so every guardian linked to them sees the same
    row. A rotation day with no row is unknown, never "nothing"."""

    __tablename__ = "student_specials"
    __table_args__ = (UniqueConstraint("student_id", "rotation_day", name="uq_student_special_day"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    rotation_day: Mapped[int] = mapped_column(Integer, nullable=False)
    subject: Mapped[str] = mapped_column(String(100), nullable=False)
    teacher: Mapped[str | None] = mapped_column(String(200), nullable=True)
    updated_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class LocalEvent(Base):
    """A community event (library, township, YMCA, concerts, ...) pulled in
    by the local_events.refresh job - the pipeline in local_events/ is a
    port of billz's events feed. Unlike SchoolContentItem this is not
    school data: it lives on /local, which is public.

    Same-source rows upsert on (source, source_event_id); a cross-source
    duplicate (same title/time/venue from two feeds) is merged into the
    first row by local_events/deduper.py rather than stored twice."""

    __tablename__ = "local_events"
    __table_args__ = (UniqueConstraint("source", "source_event_id", name="uq_local_events_source_event"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_event_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    venue_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    venue_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_min: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    price_max: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    is_free: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    categories: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    raw: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # A date a Localz provider posted for their listing ("Post a date",
    # source "localz"); gone with the listing.
    resource_service_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_services.id", ondelete="CASCADE"), nullable=True, index=True
    )
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class PageExtraction(Base):
    """What Haiku read off one page of prose (local_events/sources/theatre.py,
    event_pages.py) or one pasted late-work paragraph (routers/bucket3.py),
    keyed by a hash of the reader kind and the text, so the same text is never
    paid for twice. It was an in-process dict, which every deploy emptied: ~40
    model calls re-bought each time. Only the extracted items are kept, never
    the text itself; only someone holding the same text can look one up."""

    __tablename__ = "page_extractions"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    items: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class GeocodedPlace(Base):
    """One geocoder answer, kept so the events refresh asks about each venue
    once rather than every run (local_events/locate.py). `query` is the text
    looked up, prefixed with how ("address:", "name:"); null coordinates mean
    "asked, no match", retried after a while in case the map caught up.

    Event venues and source locations only - what a visitor types into the
    /local location box is never stored here or anywhere else."""

    __tablename__ = "geocoded_places"

    query: Mapped[str] = mapped_column(Text, primary_key=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    looked_up_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ResourceOrganization(Base):
    """The organization behind one or more community resources (HSDS
    `organization`). NJ 211 publishes no organization id, so organizations
    are matched on a normalized name (`name_key`)."""

    __tablename__ = "resource_organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    alternate_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ResourceService(Base):
    """One service at one place (HSDS `service_at_location`): the unit Localz
    searches and shows - "Food Pantry at St. John's", "LIHEAP at the Camden
    County office". Filled by the resources.refresh job (resources/), design
    in docs/LOCALZ_DESIGN.md. Public data, like local_events.

    `missing_core` names the required fields this record lacks (name,
    address, hours, phone, services); an incomplete record stays searchable
    but is never presented as a confident match. `status` goes "inactive"
    when the source stops listing it - never deleted, since a vanished food
    pantry is worth a human look. `detail_fetched_at` null means the full
    record is due (new, or its listing summary changed)."""

    __tablename__ = "resource_services"
    __table_args__ = (UniqueConstraint("source", "source_record_id", name="uq_resource_services_source_record"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_organizations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_record_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    organization_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(Text, nullable=True)
    postal_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    hours_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    eligibility_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    application_process: Mapped[str | None] = mapped_column(Text, nullable=True)
    fees: Mapped[str | None] = mapped_column(Text, nullable=True)
    required_documents: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    languages: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    accessibility: Mapped[str | None] = mapped_column(Text, nullable=True)
    transportation: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "Camden County, NJ", ... - where the service says it serves.
    service_areas: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    taxonomy_codes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    taxonomy_names: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    # Counties whose crawl place NJ 211 listed this service for ("serves
    # this place"), so a record is placed before its detail page says where
    # it serves - and a service listed for most counties reads as statewide.
    listed_in_counties: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    # Localz category keys (resources/categories.py), derived from the codes.
    categories: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    alert: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_assured_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    missing_core: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # The listing that covers this one, when status is "merged"
    # (resources/ownership.MERGED).
    merged_into_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_services.id", ondelete="SET NULL"), nullable=True, index=True
    )
    summary_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    detail_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the source first answered "no such page" for this record's own
    # page, cleared when the page reads again (resources/refresh.py).
    detail_gone_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Consecutive complete list crawls that didn't include this record.
    missed_crawls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # ---- provider portal (migration 0106, resources/portal.py) ----------
    # "public" | "confidential" | "service_area"; null = whatever the source
    # gave. A confidential listing keeps no street, town, ZIP or pin in this
    # row at all: the address lives encrypted in resource_private_addresses.
    address_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Structured weekly schedule ({"mode": "weekly"|"24_7"|"appointment"|"call",
    # "weekly": {"mon": [{"open": "09:00", "close": "12:00"}]}, "note": ...});
    # hours_text is derived from it for display and search.
    hours: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # "This week only" hours: {"week_of": <Monday ISO date>, "hours": {...}}.
    week_hours: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # A temporary closure ("Closed today" sets both to today, Eastern).
    closure_starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    closure_ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    closure_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "free" | "sliding" | "fee" (fees holds the wording and amount).
    cost_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # ---- program details (migration 0109) --------------------------------
    # "in_person" | "online" | "both"; null = not said (in person).
    delivery: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # How it takes people: {"status": "drop_in"|"open"|"waitlist"|"closed",
    # "opens_on": ISO date, "how": ...} (portal.Signup).
    signup: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # "How you can help" (migration 0110, portal.WaysToHelp): volunteer
    # roles, items to donate, a wish-list link. Never a money link.
    ways_to_help: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # When the last "Is this still right?" email went to its members
    # (resources.provider_checkin, migration 0111).
    checkin_sent_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Columns a provider set. A scraper refresh never overwrites these; a
    # differing scraped value becomes a "source_conflict" change request.
    provider_owned_fields: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class CampDetails(Base):
    """What a parent compares summer camps by, for one Localz listing
    (migration 0160, resources/camps.py). The listing itself is an ordinary
    `resource_services` row - our own (source "camps") or a ChildCareNJ /
    NJ 211 camp the camp list matched - so search, the chatbot and the
    provider portal treat camps like any other listing.

    `season_year` is the summer the details are from: most camps post next
    summer only in the new year, so a card shows last summer's details,
    labelled. `confirmed` is False when they came from a directory or search
    results rather than the camp's own pages."""

    __tablename__ = "camp_details"

    resource_service_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("resource_services.id", ondelete="CASCADE"), primary_key=True
    )
    # The camp list's key for the program (resources/summer_camps.json).
    source_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    season_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # resources/camps.SUBJECTS keys.
    subjects: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    age_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    age_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # -1 = Pre-K, 0 = kindergarten.
    grade_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    grade_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ages_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    dates_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    hours_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    free: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    financial_aid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    registration_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    registration_platform: Mapped[str | None] = mapped_column(Text, nullable=True)
    registration_opens_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    registration_opens_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What the camp says about next summer ("2027 dates posted in January").
    next_season_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    source_urls: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    checked_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)

    def assign(self, details: dict) -> None:
        """Take the camp list's details (resources/camps.details) as this
        row's own columns. Only camp_details columns: the listing's fields go
        through ownership.apply_source_fields."""
        for column, value in details.items():
            setattr(self, column, value)


class CampReminder(Base):
    """One signed-in person's "remind me when registration opens" for one
    camp (resources.camp_reminders). Keyed on the account, deleted with it.
    Sends at most one email when registration opens and one when the camp
    posts a newer summer than `season_year`, the one shown when it was set."""

    __tablename__ = "camp_reminders"
    __table_args__ = (UniqueConstraint("user_id", "resource_service_id", name="uq_camp_reminder"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    resource_service_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("resource_services.id", ondelete="CASCADE"), index=True, nullable=False
    )
    season_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    opens_sent_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    posted_sent_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)

class ResourcePrivateAddress(Base):
    """A listing's address that is never published: a confidential location
    (domestic violence shelter, safe house, youth shelter) or the mailing
    address a service-area-only program gave for verification. Encrypted at
    rest, its own table so no `select(ResourceService)` ever carries it, and
    read only by the resources.view review screens. No public schema, search,
    tally, chatbot tool or export reads this table (tests/test_provider_portal.py)."""

    __tablename__ = "resource_private_addresses"

    service_id: Mapped[str] = mapped_column(String(36), ForeignKey("resource_services.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # "confidential" | "mailing"
    address: Mapped[str] = mapped_column(EncryptedText, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ResourceOnboardingRequest(Base):
    """Someone asking for a listing in Localz (docs/LOCALZ_DESIGN.md,
    "Onboarding approval"). draft -> submitted -> in_review -> approved |
    changes_requested | rejected, plus withdrawn. Nothing here is public:
    only approval creates or links resource_services rows and memberships.

    `submission` is the form as structured data, minus the private address
    (encrypted in its own column). `contact_*` are the person to call for
    verification - never shown publicly. `ip_hash` (salted, one-way) is only
    for the "Ask to be listed" per-connection limit."""

    __tablename__ = "resource_onboarding_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    origin: Mapped[str] = mapped_column(String(20), nullable=False)  # self_serve | inquiry | admin_assisted
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # A claim of an existing (usually scraped) record.
    claimed_service_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_services.id", ondelete="SET NULL"), nullable=True
    )
    submission: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    private_address: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # {"exists": true, "connected": true, ...} - the five reviewer items.
    checklist: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Fields the reviewer asked the provider to fix.
    fields_to_fix: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    # The resource_services rows approval created or linked.
    service_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProviderMembership(Base):
    """A person who may maintain one listing. One row per (user, service):
    a scraped organization name can cover many unrelated services, so
    access is granted per listing, never per organization. Quick updates
    publish only for a verified member (`verified_at`); everything an
    unverified member changes is held for review."""

    __tablename__ = "provider_memberships"
    __table_args__ = (UniqueConstraint("user_id", "service_id", name="uq_provider_memberships_user_service"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    service_id: Mapped[str] = mapped_column(String(36), ForeignKey("resource_services.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_organizations.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="owner")  # owner | editor
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    request_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_onboarding_requests.id", ondelete="SET NULL"), nullable=True
    )
    # Verify-by-email (migration 0111): the address a *source* published for
    # a claimed listing (NJ 211's email for it), set at approval. Never one
    # the requester typed - a code sent there would prove nothing.
    verify_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ResourceChangeRequest(Base):
    """An edit to a live listing that waits for a reviewer: a provider
    changing name/address/phone/website/email, free -> fee or adding a
    category (or anything from an unverified member), or a scraper refresh
    disagreeing with a field the provider owns (`kind="source_conflict"`).
    The old value stays live until a reviewer approves."""

    __tablename__ = "resource_change_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    service_id: Mapped[str] = mapped_column(String(36), ForeignKey("resource_services.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # provider_edit | source_conflict
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    changes: Mapped[dict] = mapped_column(JSONB, nullable=False)
    before: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    private_address: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ResourceChangeLog(Base):
    """Every change to a listing from the portal or its review, and every
    review decision: who, when, before, after - so a bad edit is reverted in
    one step. `before`/`after` hold public columns only; a private address
    change is recorded as {"private_address": "changed"}, never its value."""

    __tablename__ = "resource_change_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    service_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_services.id", ondelete="SET NULL"), nullable=True, index=True
    )
    request_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_onboarding_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    change_request_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_change_requests.id", ondelete="SET NULL"), nullable=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_kind: Mapped[str] = mapped_column(String(20), nullable=False)  # provider | reviewer | system
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    before: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    after: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reverted_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)


class ResourceEligibility(Base):
    """Structured "who can come" criteria for one distinct eligibility
    sentence (resources/eligibility.py), keyed on the normalized text so the
    191 services saying "Open to the public" share one row and one
    extraction. Services find theirs by `eligibility.text_key(...)`; a
    changed sentence gets a new key, and a `version` below the extractor's
    current one is re-extracted. Matching against a visitor's answers happens
    in their browser - nothing here knows who asked."""

    __tablename__ = "resource_eligibility"

    text_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    criteria: Mapped[dict] = mapped_column(JSONB, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class FederalProgram(Base):
    """A federal program that reaches families, from its SAM.gov assistance
    listing (resources/federal.py, job resources.federal). Keyed by the ALN
    ("10.551" is SNAP), the id `program_rules` and the program cards refer
    to. Reference text only: where to apply in NJ and NJ's limits come from
    NJ pages, never from here. A listing SAM stops returning, or marks
    inactive, goes `status = "inactive"`; nothing is deleted."""

    __tablename__ = "federal_programs"

    aln: Mapped[str] = mapped_column(String(12), primary_key=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    popular_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    agency: Mapped[str | None] = mapped_column(Text, nullable=True)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Word for word from SAM.
    beneficiary_eligibility: Mapped[str | None] = mapped_column(Text, nullable=True)
    applicant_eligibility: Mapped[str | None] = mapped_column(Text, nullable=True)
    assistance_types: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    sam_program_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When SAM last returned it at all.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class FederalRecipient(Base):
    """An NJ organization paid to run one of the family programs, one row
    per recipient x ALN, from USAspending's grants and subgrants
    (resources/federal.py). Public data. Never a listing: one Localz has no
    organization for (`organization_id` null, `kind = "organization"`) is a
    "possible missing provider" for a reviewer, who dismisses it or lists it
    through the normal onboarding. `recipient_key` (its UEI, else its name)
    groups a recipient's rows, and a review decision applies to all of them."""

    __tablename__ = "federal_recipients"
    __table_args__ = (UniqueConstraint("recipient_key", "aln", name="uq_federal_recipients_key_aln"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    recipient_key: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    recipient_uei: Mapped[str | None] = mapped_column(String(12), nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    aln: Mapped[str] = mapped_column(String(12), nullable=False)
    # {"street", "city", "state", "postal_code"}: the recipient's registered
    # address, often an office rather than where the service happens.
    address: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    county: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # "prime" | "sub" | "both"
    prime_or_sub: Mapped[str] = mapped_column(String(8), nullable=False)
    # "organization" | "government" (county, town, housing authority,
    # school district) | "state" (a state agency, never suggested).
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="organization")
    organization_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_organizations.id", ondelete="SET NULL"), nullable=True
    )
    # "name" | "address": how it was matched to a Localz organization.
    match_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # "open" | "dismissed" (not a provider families need) | "listed"
    review_status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", server_default="open")
    reviewed_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Award ids and the primes that passed the money on.
    raw: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SeasonalGuide(Base):
    """A link to someone else's seasonal guide (a Halloween house map, a
    fall-festival roundup), shown while its window is open: the top-bar
    season badge, /seasonal/<season>, the Calendar banner and the chatbot.

    Links only, deliberately. These guides are other people's curation -
    the Halloween map's publisher asks in writing that her work not be
    copied or compiled into another directory - so we store a title, the
    publisher's name, the URL and a note in our own words, never their
    listings. Importing a guide's data needs the publisher's permission
    first and belongs in its own table."""

    __tablename__ = "seasonal_guides"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Groups guides under one badge and page; frontend/src/lib/seasonal.ts
    # maps a season to its emoji and heading.
    season: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    publisher: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Inclusive, in Eastern dates - shown from starts_on through ends_on.
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    # Lower first; the headline guide (the map) leads the badge's page.
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Machine translations of title + note, made on first request in a
    # language: {lang: {"hash", "title", "note"}}. A hash that no longer
    # matches the English is retranslated (routers/seasonal_guides.py).
    translations: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class SeasonalAttraction(Base):
    """A place that's open for a season - a haunted hayride, a flashlight
    corn maze, a drive-through light show, Santa at a farm - rather than a
    one-off event, which is why the local events feeds miss them. Also the
    season's few big one-day events (turkey trots, the Thanksgiving parade,
    town tree lightings): the feeds may carry those, but among hundreds of
    others, and the season's page is where people look for them.

    Our own list, built from each venue's official site (or, failing that,
    a dated news item, named in source_url), never copied from an
    aggregator's guide: the guides that list these ask not to be reused.
    Facts only - dates, nights, hours, price, the venue's own age advice -
    in our words, with verified_on saying when someone last checked."""

    __tablename__ = "seasonal_attractions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Same season keys as SeasonalGuide - the badge's page lists both.
    season: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    # haunt | hayride | corn_maze | trail | turkey_trot | race | parade | farm |
    # light_show | santa | train | market | tree_lighting | ice_rink | festival |
    # volunteer (a place or day to help out, ticket_url its sign-up, ages the
    # youngest it takes). A one-day event (a turkey trot, a tree lighting) has
    # starts_on = ends_on; frontend/src/lib/seasonal.ts gives each kind its heading.
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    venue: Mapped[str | None] = mapped_column(Text, nullable=True)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    town: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    ticket_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    # The exact nights it's open, when the venue publishes them. Null means
    # "some nights in the window" - `schedule` says which, and "open
    # tonight?" is answered as unknown rather than yes.
    open_dates: Mapped[list[date] | None] = mapped_column(ARRAY(Date), nullable=True)
    schedule: Mapped[str | None] = mapped_column(Text, nullable=True)  # "Fri–Sun, 7–10pm"
    price: Mapped[str | None] = mapped_column(Text, nullable=True)
    # family | mild | scary - from the venue's own description; null = unknown.
    scare_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ages: Mapped[str | None] = mapped_column(Text, nullable=True)  # the venue's advice, e.g. "Best for 10 and up"
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)  # where the facts were checked, if not `url`
    verified_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # A volunteer place's Localz listing: the help its volunteers give
    # (meals, food, gifts), which the card links to. Null for a day with no
    # one to help on the other side (a park cleanup, a wreath-laying).
    resource_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resource_services.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ContactMessage(Base):
    """A message sent from the public /contact form into the admins' shared
    inbox. Shared on purpose: read state is one value for every admin (who
    opened it is kept for reference), not per admin like Notification.
    No account needed to send one; user_id is filled in when the sender
    happens to be signed in."""

    __tablename__ = "contact_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message: Mapped[str] = mapped_column(String(5000), nullable=False)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    read_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)
    # A Backpack Capture problem report from My family: the update log it is
    # about. The message itself names no child; the log does, so it opens
    # only for support.view.
    capture_diagnostic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("capture_diagnostics.id", ondelete="SET NULL"), nullable=True
    )


class PageVisit(Base):
    """A daily tally of visits to a public page, broken down by where the
    visitor came from ("facebook", "direct", a referring host).

    Deliberately **aggregate only** - one counter row per (day, path,
    source), never a row per visitor. Nothing here can be traced back to a
    person, because nothing about a person is recorded: no id, no IP, no
    hash, no user agent, no session. That's a real constraint, not an
    oversight - /chcomms promises readers there's no ad tracking here, and
    a per-visitor analytics table would quietly make that untrue.

    It exists alongside Faro RUM because RUM is client-side JavaScript:
    ad blockers and privacy browsers drop a meaningful share of it, which
    is fine for spotting performance trends and useless for "how many
    people actually read the post" - the number that gets quoted to the
    district. This counter is same-origin and cheap, so it survives where
    RUM doesn't.
    """

    __tablename__ = "page_visits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # YYYY-MM-DD in the district's own timezone, not UTC - a 9pm visit is
    # "that evening" to a Cherry Hill parent, not the next morning.
    day: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(100), nullable=False)
    # "facebook" | "direct" | "google" | a referring hostname | "other", plus
    # two that aren't outside visitors: "team" (the team's flagged browsers)
    # and "crawler" (a crawler or automated browser, frontend/src/lib/
    # prerenderReady.ts). A crawler row is not a visit by a person: every
    # visit total leaves it out (routers/analytics.py:CRAWLER_SOURCE).
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)

    __table_args__ = (UniqueConstraint("day", "path", "source", name="uq_page_visits_day_path_source"),)


class PrerenderedPage(Base):
    """The crawler-facing HTML snapshot of one public page (services/prerender.py).

    In the database rather than process memory because a process-local
    cache didn't survive: two API machines each kept their own, and every
    deploy or auto-stop wiped them, so ~1,000 distinct paths were rendered
    ~3,000 times a day - each one a Playwright render on the scraper budget
    the real scans share. gzip because a page is 45-80 KB of HTML that
    compresses ~8x."""

    __tablename__ = "prerendered_pages"

    path: Mapped[str] = mapped_column(String(200), primary_key=True)
    html_gz: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    rendered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class SurveyResponse(Base):
    """One family's answers to the district-communication survey (/survey).

    Public and unauthenticated by design - the whole point is hearing from
    parents who have no reason to make an account here. That leaves no
    logged-in identity to lean on for "is this a real person", so each row
    also carries lightweight provenance: when it arrived, the browser's
    user agent, and a *salted hash* of the sender's IP - never the address
    itself, which would be personal data under GDPR for no added benefit.
    The hash is stable (and reversible on purpose, see routers/survey.py
    `_ip_hash`), so a pile of responses can be shown to
    the district as genuinely distinct submissions rather than one person
    clicking submit two hundred times. PrivacyPage.tsx discloses exactly
    this, in these words - keep the two in sync.

    `share_consent` is the respondent's own call about how their words may
    be used: "anonymous" (default) strips their name from anything shown
    to the district, "named" lets it be attached. Their email is never
    shared either way - it's only there so they can be followed up with.
    """

    __tablename__ = "survey_responses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # School ids the respondent's children attend - a list, since plenty of
    # families span two or three schools, which is itself the problem this
    # whole project exists for.
    school_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # 1 (very frustrated) - 5 (works well). Nullable: skipping it is a
    # legitimate answer and better than forcing a number nobody meant.
    satisfaction: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Stable keys from the frontend's canonical list (SurveyPage.tsx), e.g.
    # "absence" / "bell_schedule" / "pta" - kept as given rather than a
    # lookup table, since the list is presentational and versioning it in
    # the database would buy nothing here.
    pain_points: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    missing_info: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    comments: Mapped[str | None] = mapped_column(String(5000), nullable=True)
    submitter_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    submitter_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # "anonymous" | "named"
    share_consent: Mapped[str] = mapped_column(String(20), default="anonymous", nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(400), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True, nullable=False)
    # "guardian_matched" | "invite_accepted"
    type: Mapped[str] = mapped_column(String(30), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    student_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("students.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------------------
# Bucket 3: a guardian's own Backpack Capture imports (Classroom/Genesis).
#
# Deliberately separate in kind from every table above this line: those are
# all public, admin-managed, shared data (schools, calendar, newsletters).
# These five are personal and credentialed - owned by the importing
# guardian, scoped to one of their linked Students, never admin-managed or
# scheduled. See CLAUDE.md's "Access model" section and the sibling
# backpack-capture repo's docs/DESIGN.md, which explicitly ruled out
# merging this into schoolz's public model - reversed by explicit product
# decision (2026-09-14): "people won't use it otherwise". The access-model
# boundary this preserves is per-request auth + guardian ownership, not
# "never in this codebase".
# ---------------------------------------------------------------------------


class Bucket3Capture(Base):
    """One imported capture envelope from Backpack Capture, archived
    verbatim for re-extraction - same reasoning as SmoreBlock's content
    retention. `content_hash` dedups re-imports of an unchanged page
    (a person can export/upload the same file twice); a changed capture of
    the same URL is a new row, an append-only log rather than an overwrite,
    since the raw text is what a future reducer/parser fix would need to
    re-run against. A page that goes back to text it had before (work
    unsubmitted, then turned in again) moves that row's `captured_at` up
    instead: reprocess replays in `captured_at` order, and the latest look
    has to land last."""

    __tablename__ = "bucket3_captures"
    __table_args__ = (
        UniqueConstraint("student_id", "source_url", "content_hash", name="uq_bucket3_capture_dedup"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    adapter: Mapped[str] = mapped_column(String(20), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reduced_text: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class Bucket3SyncState(Base):
    """When each source was last read for a student, and how the last
    Backpack Capture walk ended - Gradez's "Updated 2 h ago". Not derivable
    from Bucket3Capture: an unchanged page is skipped there as a duplicate,
    so its newest row says when something last *changed*, not when anyone
    last looked."""

    __tablename__ = "bucket3_sync_state"

    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("students.id", ondelete="CASCADE"), primary_key=True
    )
    classroom_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    genesis_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    walk_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    walk_detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    walk_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ChildScheduleBlock(Base):
    """One period's schedule info for a student, from a Genesis capture.
    `source` is "list" (full-year, no clock times) or "daily" (today's
    times only) - both exist because Genesis itself renders two different
    views with complementary data (see backpack-capture's docs/DESIGN.md).
    Idempotent: re-importing the same period just updates this row."""

    __tablename__ = "child_schedule_blocks"
    __table_args__ = (
        UniqueConstraint("student_id", "source", "period", "schedule_date", "term", name="uq_child_schedule_block"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # "list" | "daily"
    period: Mapped[str] = mapped_column(String(10), nullable=False)
    schedule_date: Mapped[str | None] = mapped_column(String(10), nullable=True)  # "daily" rows only, MM/DD
    course_name: Mapped[str] = mapped_column(String(255), nullable=False)
    teacher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    room: Mapped[str | None] = mapped_column(String(50), nullable=True)
    term: Mapped[str | None] = mapped_column(String(20), nullable=True)  # FY/S1/S2 - "list" rows
    days: Mapped[str | None] = mapped_column(String(20), nullable=True)  # "123456" - "list" rows
    time_start: Mapped[str | None] = mapped_column(String(20), nullable=True)  # "daily" rows
    time_end: Mapped[str | None] = mapped_column(String(20), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ChildDayCycle(Base):
    """Which rotation-day cycle a given calendar date was, per Genesis's
    own "Today's Cycle" field. One row per (student, date) - idempotent,
    the latest import for a date wins."""

    __tablename__ = "child_day_cycles"
    __table_args__ = (UniqueConstraint("student_id", "schedule_date", name="uq_child_day_cycle"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    schedule_date: Mapped[str] = mapped_column(String(10), nullable=False)
    cycle_label: Mapped[str] = mapped_column(String(20), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ChildWorkItem(Base):
    """One assignment/material/announcement parsed from a Classroom
    capture. Idempotent via (student_id, external_uid) - external_uid
    prefers Classroom's own stream-item id, falling back to a
    course+title hash when no id was recoverable (same fallback strategy
    SchoolContentItem.external_uid uses)."""

    __tablename__ = "child_work_items"
    __table_args__ = (UniqueConstraint("student_id", "external_uid", name="uq_child_work_item"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    external_uid: Mapped[str] = mapped_column(String(255), nullable=False)
    course_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    course_external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    item_type: Mapped[str] = mapped_column(String(20), nullable=False)  # assignment|material|announcement|quiz|question
    due_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)  # resolved ISO date, best-effort
    status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # When a Classwork list last showed this item's row, the one page whose
    # silence means "not finished" (bucket3_extract.WorkItem.status_read).
    # That reading replaces `status`, clearing it too, unless a newer one is
    # already in; other pages only ever fill a status in.
    status_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Kids view v2 enrichment (docs/KIDS_VIEW_V2_DESIGN.md §2-3), confirmed
    # real in captures: "<Teacher> posted a new assignment: <Title>",
    # "Posted Sep 11" / "Created\nSep 3", and an announcement's body text.
    teacher_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    posted_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    posted_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    body: Mapped[str | None] = mapped_column(String, nullable=True)
    # From the item's own detail page (.../a/<id>/details), never the
    # classwork/stream cards - Classroom shows a point value there even
    # before anything is graded ("100 points"), but the grid/feed cards
    # this table is otherwise built from never carry it at all. See
    # services/bucket3_extract.py:extract_classroom_detail_points.
    points_possible: Mapped[float | None] = mapped_column(nullable=True)
    # From the same page (extract_classroom_detail_content): what the teacher
    # wrote to do, and the names of what is attached. Null until one is read.
    instructions: Mapped[str | None] = mapped_column(String, nullable=True)
    materials: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ChildWorkItemProgress(Base):
    """A person marking a Classroom item done (or explicitly not done) in
    schoolz, independent of what Classroom itself says - its status can lag.
    One shared row per (student, item): the student and every guardian see
    and change the same state; last write wins, and marked_by_user_id is kept
    so the UI can say who changed it rather than silently flipping shared
    state."""

    __tablename__ = "child_work_item_progress"
    __table_args__ = (UniqueConstraint("student_id", "work_item_id", name="uq_child_work_item_progress"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    work_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("child_work_items.id", ondelete="CASCADE"), nullable=False
    )
    done: Mapped[bool] = mapped_column(Boolean, nullable=False)
    marked_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class AssignmentSuggestion(Base):
    """An AI "how to approach this" note for one assignment title in one class,
    shared by every student in that course section (docs/KIDS_VIEW_V2_DESIGN.md
    §7, tier A) - consistent advice across the class, and one API call no
    matter how many families ask. Keyed by the district course/section code
    when known (services/kids_view.py:course_key) and bucket3_extract's
    normalize_title. Generated from the title and course name ONLY - never
    anything student-specific. `declined` records that the title was too vague
    to say anything concrete, so it isn't re-sent on every click."""

    __tablename__ = "assignment_suggestions"
    __table_args__ = (
        UniqueConstraint("course_code", "course_section", "normalized_title", name="uq_assignment_suggestion"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    course_code: Mapped[str] = mapped_column(String(120), nullable=False)
    course_section: Mapped[str] = mapped_column(String(20), nullable=False)
    normalized_title: Mapped[str] = mapped_column(String(500), nullable=False)
    suggestion_text: Mapped[str | None] = mapped_column(String, nullable=True)
    declined: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ChildCourseGrade(Base):
    """Current overall grade for one (student, course, marking period),
    from a Genesis "Course Summary" capture. `course_code`/`course_section`
    are Genesis's own identifiers (from the gradebook URL) - the
    deterministic link to a Classroom course, since a Classroom course
    name embeds this exact "<code>-<section>" pair (confirmed real, see
    services/bucket3_extract.py:course_codes_from_name). `course_name` is
    filled in when that link resolves; left null otherwise rather than
    blocking the import - a course code with no matching Classroom capture
    yet is still real, useful data."""

    __tablename__ = "child_course_grades"
    __table_args__ = (
        UniqueConstraint("student_id", "course_code", "course_section", "marking_period", name="uq_child_course_grade"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    course_code: Mapped[str] = mapped_column(String(20), nullable=False)
    course_section: Mapped[str] = mapped_column(String(10), nullable=False)
    course_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    marking_period: Mapped[str] = mapped_column(String(10), nullable=False)
    grade_percent: Mapped[float | None] = mapped_column(nullable=True)
    last_grade_posted: Mapped[str | None] = mapped_column(String(20), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ChildGradeEntry(Base):
    """One assignment from a Genesis gradebook capture: "Course Summary" (one
    class, its graded work) or "List Assignments" (every class, graded or
    not, each under the marking period Genesis files it in) - this is
    Genesis's own record of what was assigned
    and graded, kept separate from ChildWorkItem (Classroom's record of
    the same kind of thing) specifically so the two can be reconciled
    rather than merged - see the audit endpoint, built because teachers
    don't reliably keep both systems in sync (real motivating case: a
    grade appearing in Genesis for an assignment never posted to
    Classroom, or vice versa). No stable id exists in Genesis's own markup
    (unlike Classroom's stream-item-id), so external_uid is a content hash
    of (course_code, normalized title, weekday_date) - the same
    content-hash fallback ChildWorkItem uses when Classroom itself has no
    id to give."""

    __tablename__ = "child_grade_entries"
    __table_args__ = (UniqueConstraint("student_id", "external_uid", name="uq_child_grade_entry"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    external_uid: Mapped[str] = mapped_column(String(255), nullable=False)
    course_code: Mapped[str] = mapped_column(String(20), nullable=False)
    course_section: Mapped[str] = mapped_column(String(10), nullable=False)
    course_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    marking_period: Mapped[str | None] = mapped_column(String(10), nullable=True)
    weekday_date: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    score_earned: Mapped[float | None] = mapped_column(nullable=True)
    score_possible: Mapped[float | None] = mapped_column(nullable=True)
    percent: Mapped[float | None] = mapped_column(nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_updated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # When a capture first showed a score or a mark (Missing, Exempt, ...) on
    # it (bucket3_extract.is_graded): the family feed's news. Null while it's
    # listed with nothing graded.
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The List Assignments range ("MP1") that last listed it. A later complete
    # read of that range without it removes it, if it was never graded.
    listed_in: Mapped[str | None] = mapped_column(String(10), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ChildMarkingPeriod(Base):
    """One marking period's date range, from a Genesis "Grade Summary"
    (weeklysummary) capture - the same district-wide MP calendar every
    course on that page repeats identically. Stored per-student (a
    guardian's own copy) rather than merged into the shared District/
    SchoolContentItem tables that public schoolz data lives in - kept
    simple on purpose; cross-checking against that public data (when a
    matching district marking-period scan exists) happens at read time in
    routers/bucket3.py, not by writing into those tables from here.

    Why this matters (explicit product reasoning, 2026-09-14): a
    "missing" assignment from a marking period that already ended doesn't
    matter any more - it can't be made up, it's not a current problem, and
    listing it anyway is exactly the clutter that makes it hard for a
    parent (or the student) to see what actually still needs attention.
    The audit endpoint uses the current marking period (whichever range
    contains today) to filter what counts as "missing right now"."""

    __tablename__ = "child_marking_periods"
    __table_args__ = (UniqueConstraint("student_id", "label", name="uq_child_marking_period"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String(10), nullable=False)  # "MP1".."MP4"
    start_date: Mapped[str] = mapped_column(String(10), nullable=False)
    end_date: Mapped[str] = mapped_column(String(10), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class CourseLatePolicy(Base):
    """What one teacher's syllabus says happens to late work in one class.

    Per (student, course) rather than shared per course section the way
    AssignmentSuggestion is, deliberately: this is transcribed by one family
    from a paper handout, so a mistyped rule must not reach another family's
    dashboard, and an IEP/504 accommodation genuinely differs per student.

    `shape` is a closed set covering what real syllabi actually say:
      full_credit   - late work accepted at full credit
      flat          - a single deduction (`penalty_pct`)
      daily_decay   - `penalty_per_day`, never below `floor_pct`
      window        - full credit within `window_days`, nothing after
      tiered        - explicit `steps` [{"days": n, "credit_pct": n}, ...]
      not_accepted  - no late work at all
    `accepted_until` is "marking_period_end", an ISO date, or null for open-
    ended. `applies_to_types` narrows the rule to certain ChildWorkItem
    item_types (the common "homework only, not tests/projects" case); null
    means every type.

    `source_text` is the sentence it was transcribed from, kept so the
    dashboard can always answer "why does it think that" with the teacher's
    own words rather than asking anyone to trust a parsed rule."""

    __tablename__ = "course_late_policies"
    __table_args__ = (
        UniqueConstraint("student_id", "course_code", "course_section", name="uq_course_late_policy"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    # Same (code, section) pair kids_view.course_key returns - a Genesis
    # course code when known, else a "slug:"/"name:" fallback.
    course_code: Mapped[str] = mapped_column(String(120), nullable=False)
    course_section: Mapped[str] = mapped_column(String(20), nullable=False)
    course_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    shape: Mapped[str] = mapped_column(String(20), nullable=False)
    penalty_pct: Mapped[float | None] = mapped_column(nullable=True)
    penalty_per_day: Mapped[float | None] = mapped_column(nullable=True)
    floor_pct: Mapped[float | None] = mapped_column(nullable=True)
    window_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    steps: Mapped[list | None] = mapped_column(JSON, nullable=True)
    accepted_until: Mapped[str | None] = mapped_column(String(30), nullable=True)
    applies_to_types: Mapped[list | None] = mapped_column(JSON, nullable=True)
    extension_by_request: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_text: Mapped[str | None] = mapped_column(String, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class WorkItemLateException(Base):
    """A teacher said yes to this one assignment: "turn it in by X and I'll
    take it."

    Confirmed to happen with more than one teacher, which is why it's a
    first-class record rather than a note in a text field. It overrides the
    class's CourseLatePolicy for this item only, in both directions - it can
    reopen work the policy calls closed (the common case), and it can carry
    its own credit when the teacher stated one.

    `accepted_until` is "marking_period_end" or an ISO date, same vocabulary
    CourseLatePolicy uses. `credit_pct` is null when the teacher only moved
    the deadline and said nothing about points - see kids_view.late_credit
    for what that falls back to.

    Shared per (student, item) like ChildWorkItemProgress, not per guardian:
    the student and every guardian see and change the same record, because
    the exception is a fact about the assignment, not one person's view of
    it. `granted_note` keeps the teacher's own words where they were given,
    for the same reason CourseLatePolicy keeps source_text - so the app can
    always say why it thinks the work is still live."""

    __tablename__ = "work_item_late_exceptions"
    __table_args__ = (UniqueConstraint("student_id", "work_item_id", name="uq_work_item_late_exception"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    work_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("child_work_items.id", ondelete="CASCADE"), nullable=False
    )
    accepted_until: Mapped[str] = mapped_column(String(30), nullable=False)
    credit_pct: Mapped[float | None] = mapped_column(nullable=True)
    granted_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recorded_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class CourseDisplayPreference(Base):
    """One person's own rename/recolor of one class - Gradez's "give the
    class a display name/color that's editable" feature.

    Keyed by (user_id, course_key), deliberately NOT student_id. This is a
    fact about the PERSON who picked it, not about the student the class
    belongs to - a Student row is shared across every linked guardian
    (see the domain-model docs), and if this were keyed by student_id
    instead, one guardian's rename would show up for every other guardian
    and the kid too. Explicit product requirement (2026-09-20): this must
    stay local to the account that made the change. Keying on the account
    rather than the device is the whole point of moving this server-side
    at all - it's what makes the pick follow that person across their own
    devices while staying invisible to everyone else who can see the same
    student's data.

    A guardian with two kids in the same class shares one row for it
    across both - the color/name is the person's own scheme for that
    class, not specific to which kid is taking it."""

    __tablename__ = "course_display_preferences"
    __table_args__ = (UniqueConstraint("user_id", "course_key", name="uq_course_display_preference"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    course_key: Mapped[str] = mapped_column(String(120), nullable=False)
    custom_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    custom_color: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ConsentRecord(Base):
    """One grant of consent by one person for one purpose (Localz saved
    profile; purposes and the current policy version live in
    `resources/saved_profile.py`). Withdrawing sets `withdrawn_at`; a grant
    made under an older `policy_version` doesn't count, so changing what's
    collected asks again. Keyed on the account, never a Student."""

    __tablename__ = "consent_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    purpose: Mapped[str] = mapped_column(String(40), nullable=False)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ServicesProfile(Base):
    """A person's saved Localz answers ("My services profile"), so they can
    reuse them anywhere they're signed in. The whole profile is one JSON
    blob encrypted with its own derived key and never stored in plaintext,
    so nothing in it is queryable in SQL, on purpose.

    Keyed on `user_id`, never a Student or a household: a Student is shared
    by every linked guardian, and a co-parent must never see or infer
    another guardian's services profile. Only the owner can read it; no
    permission, role or API key reaches it. Deleting is a hard delete."""

    __tablename__ = "services_profiles"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    profile: Mapped[str] = mapped_column(EncryptedText(purpose="services_profile", required=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    # For the alerts work (not built): off until then.
    alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    alert_frequency: Mapped[str | None] = mapped_column(String(20), nullable=True)


class HelpRequest(Base):
    """A record that the student asked their teacher for help on one item,
    and which *kind* of stuck they picked.

    Stored for two reasons, neither of them surveillance: it lets the item
    show "you asked about this" instead of looking untouched, and it makes a
    pattern visible ("every Geometry assignment, she can't tell what's being
    asked") that a single email never would. The email body itself is
    deliberately NOT stored - it goes straight to the student's own mail app
    via mailto: and schoolz never sees whether or what they actually sent."""

    __tablename__ = "help_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("students.id", ondelete="CASCADE"), index=True, nullable=False
    )
    work_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("child_work_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # See services/help_requests.py:KINDS - "what_to_hand_in" | "dont_remember"
    # | "how_to_start" | "dont_understand" | "cant_find".
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    teacher_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class CapturePageKind(Base):
    """Running catalog of distinct page shapes seen across every
    guardian's Backpack Capture imports - shared metadata about what the
    extension has captured so far (which URL patterns exist, how often),
    not per-student and never exposing any guardian's or student's actual
    content. Admin-visible only. This is the "map of the pages being
    navigated" - it grows automatically as new page shapes are imported,
    the same way it would if the extension gained new adapters."""

    __tablename__ = "capture_page_kinds"

    pattern: Mapped[str] = mapped_column(String(100), primary_key=True)
    adapter: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    example_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class AppSetting(Base):
    """Small admin-editable runtime settings, one JSON value per key - so a
    switch like which model the chatbot runs on is a click in /admin, not an
    env var and a redeploy. Read through a short in-process cache by the code
    that owns each key (e.g. services/chat_settings.py for "chatbot"). Also the
    odd fact a job must remember across deploys
    (services/digitalsports.py:REFUSAL_KEY)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    updated_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class AuditNotPublished(Base):
    """A data point a school (or its district) confirmed it doesn't publish -
    the data audit's "Mark as not published". It keeps the cell at "not
    collecting" (still counted in the score; only "not applicable" is left
    out) but swaps "no source set" for a reason a district can read, so the
    gap stops looking like our oversight. `data_point` is a key from
    services/data_audit.py:DATA_POINTS, not a foreign key."""

    __tablename__ = "audit_not_published"
    __table_args__ = (UniqueConstraint("school_id", "data_point", name="uq_audit_not_published_school_point"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    school_id: Mapped[str] = mapped_column(String(36), ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    data_point: Mapped[str] = mapped_column(String(30), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class OutboundEmail(Base):
    """One email schoolz sends (services/mailer.py): queued in the request
    that causes it, sent right after, retried by the hourly email.outbox
    job. The address and body are encrypted while queued and erased once
    sent, failed or expired; the row (kind, status, times) stays 30 days
    for counts, then goes."""

    __tablename__ = "outbound_emails"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    # What it's about, for rate limits (a membership id for a code).
    ref: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    to_address: Mapped[str | None] = mapped_column(EncryptedText(purpose="outbound_email"), nullable=True)
    subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str | None] = mapped_column(EncryptedText(purpose="outbound_email"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")  # queued|sent|failed|expired
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    # A code is useless after its 15 minutes: never send it late.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChatRateWindow(Base):
    """Chat messages per connection per fixed window (routers/chat.py).

    In the database rather than in memory, so the limit holds across API
    machines and survives deploys and auto-stops. Keeps a salted hash of the
    address, never the address; rows older than a day are deleted as new
    windows open.
    """

    __tablename__ = "chat_rate_windows"

    ip_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, index=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class RateWindow(Base):
    """Requests per account or connection per fixed window, for routes where
    one caller could otherwise do too much (services/rate_limit.py): adding
    children, the Kids View model calls. In the database for the same reasons
    as ChatRateWindow. `key` is an account id or a connection's salted hash,
    never an address; a bucket's old rows are deleted as new windows open."""

    __tablename__ = "rate_windows"

    bucket: Mapped[str] = mapped_column(String(40), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, index=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AuditEvent(Base):
    """Who did what to whom (services/audit.py): access, roles, keys, secret
    approvals, connections, invites and account deletion.

    Append-only: a database trigger refuses UPDATE and DELETE, so a bug or a
    compromised process can't rewrite history. No foreign keys, so deleting
    a user or key never deletes their history. Holds no secrets: targets are
    ids and names, never tokens, keys or passwords. The address is a salted
    hash, like the survey's, reversible on purpose (routers/survey.py
    `_ip_hash`); the privacy page promises no raw IPs and says so.
    """

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    # success (2xx/3xx), denied (401/403), failed (anything else)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # session, api_key, or None (unauthenticated: an OAuth callback, a device poll)
    credential: Mapped[str | None] = mapped_column(String(16), nullable=True)
    api_key_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    method: Mapped[str | None] = mapped_column(String(8), nullable=True)
    route: Mapped[str | None] = mapped_column(String(200), nullable=True)
    target: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
