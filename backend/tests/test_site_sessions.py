"""Signing in to our other sites with a schoolz account
(routers/site_sessions.py) and what each site's key reaches (sites.py)."""
import base64
import hashlib
import os
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update

import database
from main import app
from models import AuditEvent, SiteSession, SiteSignInCode, User
from routers import site_sessions
from sites import SITES
from tests.test_route_gates import route_gates

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _register(client: AsyncClient, *, admin: bool = False) -> tuple[str, dict]:
    email = f"sites_{uuid.uuid4().hex[:10]}@example.com"
    res = await client.post(
        "/auth/register", json={"email": email, "username": f"u_{uuid.uuid4().hex[:10]}", "password": "password123"}
    )
    assert res.status_code == 201, res.text
    if admin:
        async with database.SessionLocal() as db:
            await db.execute(update(User).where(User.email == email).values(is_admin=True))
            await db.commit()
    return email, _auth(res.json()["access_token"])


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


async def _authorize(client: AsyncClient, who: dict, site: str, challenge: str) -> dict:
    res = await client.post("/site-sessions/authorize", headers=who, json={"site": site, "challenge": challenge})
    assert res.status_code == 200, res.text
    return res.json()


async def _sign_in(client: AsyncClient, who: dict, site: str, user_agent: str = IPHONE) -> dict:
    verifier, challenge = _pkce()
    code = (await _authorize(client, who, site, challenge))["code"]
    res = await client.post(
        "/site-sessions/token", json={"code": code, "verifier": verifier}, headers={"User-Agent": user_agent}
    )
    assert res.status_code == 200, res.text
    assert res.json()["key"].startswith("szs_") and res.json()["site"] == site
    return _auth(res.json()["key"])


def test_every_route_a_site_lists_is_a_real_signed_in_route():
    gates = {(method, path): gate for path, method, gate in route_gates()}
    for site in SITES.values():
        assert {r: gates.get(r) for r in site.routes} == dict.fromkeys(site.routes, "login"), site.key


@pytest.mark.anyio
@pytest.mark.parametrize("site", sorted(SITES))
async def test_a_site_key_is_refused_on_every_other_gated_route(site):
    """Even a super admin's, and even on another site's routes."""
    reached = []
    async with _client() as client:
        _, boss = await _register(client, admin=True)
        key = await _sign_in(client, boss, site)
        for path, method, gate in route_gates():
            if gate in ("public", "optional") or (method, path) in SITES[site].routes:
                continue
            url = re.sub(r"\{[^}]+\}", "1", path)
            res = await client.request(method, url, headers=key, json={} if method in ("POST", "PUT", "PATCH") else None)
            # A school is looked up before the gate: a made-up one is a 404.
            if res.status_code != 403 and not (res.status_code == 404 and "{school_id}" in path):
                reached.append(f"{method} {path} ({gate}) -> {res.status_code}")
    assert reached == [], "\n".join(reached)


@pytest.mark.anyio
async def test_each_site_does_its_own_job_and_not_the_others():
    async with _client() as client:
        _, me = await _register(client)
        campz, localz = await _sign_in(client, me, "campz"), await _sign_in(client, me, "localz")
        assert (await client.get("/camps/reminders", headers=campz)).status_code == 200
        assert (await client.get("/me/saved-answers", headers=localz)).status_code == 200
        assert (await client.get("/provider-portal/requests", headers=localz)).status_code == 200
        # Localz shows the camp pages until Campz does (docs/SITES_DESIGN.md, step 3).
        assert (await client.get("/camps/reminders", headers=localz)).status_code == 200
        assert (await client.get("/students", headers=localz)).status_code == 403
        assert (await client.get("/me/saved-answers", headers=campz)).status_code == 403


@pytest.mark.anyio
async def test_a_public_page_reads_a_site_key_as_a_visitor():
    async with _client() as client:
        _, me = await _register(client)
        key = await _sign_in(client, me, "campz")
        assert (await client.get("/districts", headers=key)).status_code == 200


@pytest.mark.anyio
async def test_a_site_learns_only_what_its_header_needs():
    async with _client() as client:
        email, me = await _register(client)
        res = await client.get("/site-sessions/self", headers=await _sign_in(client, me, "campz"))
        assert res.json() == {"site": "campz", "email": "s***@example.com", "preferred_language": None, "staff": False}
        assert email not in res.text
        _, boss = await _register(client, admin=True)
        assert (await client.get("/site-sessions/self", headers=await _sign_in(client, boss, "campz"))).json()["staff"]
        # schoolz's own sign-in isn't a site's.
        assert (await client.get("/site-sessions/self", headers=me)).status_code == 400
        assert (await client.post("/site-sessions/self/revoke", headers=me)).status_code == 400


@pytest.mark.anyio
async def test_a_code_works_once_and_only_with_its_verifier():
    async with _client() as client:
        _, me = await _register(client)
        verifier, challenge = _pkce()
        code = (await _authorize(client, me, "campz", challenge))["code"]
        body = {"code": code, "verifier": verifier}
        assert (await client.post("/site-sessions/token", json=body)).status_code == 200
        assert (await client.post("/site-sessions/token", json=body)).status_code == 400

        # A wrong verifier spends the code, so it can't be guessed at.
        code = (await _authorize(client, me, "campz", challenge))["code"]
        wrong = await client.post("/site-sessions/token", json={"code": code, "verifier": secrets.token_urlsafe(48)})
        assert wrong.status_code == 400
        assert (await client.post("/site-sessions/token", json={"code": code, "verifier": verifier})).status_code == 400


@pytest.mark.anyio
async def test_a_code_expires_and_a_newer_one_replaces_it():
    async with _client() as client:
        email, me = await _register(client)
        verifier, challenge = _pkce()
        first = (await _authorize(client, me, "campz", challenge))["code"]
        second = (await _authorize(client, me, "campz", challenge))["code"]
        assert (await client.post("/site-sessions/token", json={"code": first, "verifier": verifier})).status_code == 400
        async with database.SessionLocal() as db:
            user_id = await db.scalar(select(User.id).where(User.email == email))
            await db.execute(
                update(SiteSignInCode)
                .where(SiteSignInCode.user_id == user_id)
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
            await db.commit()
        assert (await client.post("/site-sessions/token", json={"code": second, "verifier": verifier})).status_code == 400


@pytest.mark.anyio
async def test_where_the_code_goes_never_comes_from_the_request(monkeypatch):
    async with _client() as client:
        _, me = await _register(client)
        _, challenge = _pkce()
        assert (await _authorize(client, me, "campz", challenge))["callback_url"] == "http://campz.localhost:5173/signed-in"
        for site in ("schoolz", "gradez", "https://evil.com"):
            res = await client.post("/site-sessions/authorize", headers=me, json={"site": site, "challenge": challenge})
            assert res.status_code == 404, site
        assert (
            await client.post("/site-sessions/authorize", headers=me, json={"site": "campz", "challenge": "short"})
        ).status_code == 422
        # In prod a site takes sign-ins only once it answers at its address.
        monkeypatch.setattr(site_sessions, "is_deployed", lambda: True)
        res = await client.post("/site-sessions/authorize", headers=me, json={"site": "campz", "challenge": challenge})
        assert res.status_code == (200 if SITES["campz"].live else 404)


@pytest.mark.anyio
async def test_a_person_sees_and_ends_their_own_sign_ins_only():
    async with _client() as client:
        _, me = await _register(client)
        _, other = await _register(client)
        phone, theirs = await _sign_in(client, me, "campz"), await _sign_in(client, other, "campz")
        await _sign_in(client, me, "localz", "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) Chrome/140")
        mine = (await client.get("/site-sessions", headers=me)).json()
        assert {(s["site"], s["device"]) for s in mine} == {("campz", "iPhone"), ("localz", "Chromebook")}
        assert not any("key" in field for s in mine for field in s)

        campz_id = next(s["id"] for s in mine if s["site"] == "campz")
        assert (await client.delete(f"/site-sessions/{campz_id}", headers=other)).status_code == 404
        assert (await client.delete(f"/site-sessions/{campz_id}", headers=me)).status_code == 204
        assert (await client.get("/camps/reminders", headers=phone)).status_code == 401
        assert (await client.get("/camps/reminders", headers=theirs)).status_code == 200


@pytest.mark.anyio
async def test_a_sites_sign_out_ends_that_one_and_schoolzs_ends_them_all():
    async with _client() as client:
        _, me = await _register(client)
        campz, localz = await _sign_in(client, me, "campz"), await _sign_in(client, me, "localz")
        again = await _sign_in(client, me, "campz")
        assert (await client.post("/site-sessions/self/revoke", headers=campz)).status_code == 204
        assert (await client.get("/camps/reminders", headers=campz)).status_code == 401
        assert (await client.get("/camps/reminders", headers=again)).status_code == 200

        verifier, challenge = _pkce()
        waiting = (await _authorize(client, me, "campz", challenge))["code"]
        assert (await client.delete("/site-sessions", headers=me)).status_code == 204
        assert (await client.get("/camps/reminders", headers=again)).status_code == 401
        assert (await client.get("/me/saved-answers", headers=localz)).status_code == 401
        assert (await client.post("/site-sessions/token", json={"code": waiting, "verifier": verifier})).status_code == 400


@pytest.mark.anyio
async def test_changing_the_password_and_deleting_the_account_end_them():
    async with _client() as client:
        email, me = await _register(client)
        key = await _sign_in(client, me, "campz")
        changed = await client.post(
            "/auth/change-password", headers=me, json={"current_password": "password123", "new_password": "password456"}
        )
        assert changed.status_code == 204
        assert (await client.get("/camps/reminders", headers=key)).status_code == 401

        key = await _sign_in(client, me, "campz")
        async with database.SessionLocal() as db:
            user_id = await db.scalar(select(User.id).where(User.email == email))
        gone = await client.request("DELETE", "/auth/me", headers=me, json={"confirm": "DELETE", "password": "password456"})
        assert gone.status_code == 204, gone.text
        assert (await client.get("/camps/reminders", headers=key)).status_code == 401
        async with database.SessionLocal() as db:
            assert await db.scalar(select(func.count()).select_from(SiteSession).where(SiteSession.user_id == user_id)) == 0


@pytest.mark.anyio
async def test_a_sign_in_ends_after_going_unused_and_using_it_extends_it():
    async with _client() as client:
        email, me = await _register(client)
        key = await _sign_in(client, me, "campz")
        idle, now = SITES["campz"].idle, datetime.now(UTC)
        async with database.SessionLocal() as db:
            user_id = await db.scalar(select(User.id).where(User.email == email))

        async def row(**values) -> SiteSession:
            async with database.SessionLocal() as db:
                if values:
                    await db.execute(update(SiteSession).where(SiteSession.user_id == user_id).values(**values))
                    await db.commit()
                return (await db.execute(select(SiteSession).where(SiteSession.user_id == user_id))).scalar_one()

        await row(last_used_at=now - timedelta(days=80), expires_at=now + timedelta(days=10))
        assert (await client.get("/camps/reminders", headers=key)).status_code == 200
        assert (await row()).expires_at >= now + idle

        await row(expires_at=now - timedelta(seconds=1))
        assert (await client.get("/camps/reminders", headers=key)).status_code == 401
        assert (await client.get("/site-sessions", headers=me)).json() == []


@pytest.mark.anyio
async def test_only_so_many_sign_ins_are_kept(monkeypatch):
    monkeypatch.setattr(site_sessions, "MAX_PER_USER", 2)
    async with _client() as client:
        _, me = await _register(client)
        oldest, *newer = [await _sign_in(client, me, "campz") for _ in range(3)]
        assert (await client.get("/camps/reminders", headers=oldest)).status_code == 401
        assert [(await client.get("/camps/reminders", headers=k)).status_code for k in newer] == [200, 200]


@pytest.mark.anyio
async def test_nothing_secret_is_stored_and_the_audit_log_has_it():
    async with _client() as client:
        email, me = await _register(client)
        key = await _sign_in(client, me, "campz")
        assert (await client.post("/site-sessions/self/revoke", headers=key)).status_code == 204
        await _sign_in(client, me, "campz")
        async with database.SessionLocal() as db:
            user_id = await db.scalar(select(User.id).where(User.email == email))
            stored = (await db.execute(select(SiteSession).where(SiteSession.user_id == user_id))).scalar_one()
            assert len(stored.key_hash) == 64 and not stored.key_hash.startswith("szs_") and len(stored.key_prefix) == 12
            rows = (
                await db.execute(
                    select(AuditEvent.action, AuditEvent.credential, AuditEvent.target).where(
                        AuditEvent.action.like("site_session.%"),
                        (AuditEvent.actor_user_id == user_id) | (AuditEvent.target["user_id"].astext == user_id),
                    )
                )
            ).all()
        seen = [(a, c) for a, c, _ in rows]
        assert ("site_session.authorize", "session") in seen
        assert ("site_session.issued", None) in seen
        assert ("site_session.revoke_self", "site_key") in seen
        assert "szs_" not in str([t for *_, t in rows])


@pytest.mark.parametrize(
    ("user_agent", "label"),
    [
        (IPHONE, "iPhone"),
        ("Mozilla/5.0 (Linux; Android 15; Pixel 9) Chrome/140 Mobile", "Android"),
        ("Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) Chrome/140", "Chromebook"),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605", "Mac"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140", "Windows"),
        ("curl/8", None),
        (None, None),
    ],
)
def test_a_device_is_named_by_its_kind(user_agent, label):
    assert site_sessions.device_label(user_agent) == label
