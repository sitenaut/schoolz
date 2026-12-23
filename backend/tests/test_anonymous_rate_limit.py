"""One address can't use up the database connections everyone shares
(anonymous_rate_limit.py), and nobody who should be let through is slowed."""
import logging

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.middleware.cors import CORSMiddleware

import main
from anonymous_rate_limit import AnonymousRateLimitMiddleware, Limiter, bucket_key

pytestmark = pytest.mark.anyio

# Real public addresses: Python calls the documentation ranges private.
PUBLIC_A, PUBLIC_B = "8.8.8.8", "1.1.1.1"


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _on_fly(monkeypatch):
    monkeypatch.setenv("FLY_MACHINE_ID", "m1")


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def limiter(clock):
    return Limiter(burst=3, per_second=1, clock=clock)


@pytest.fixture
async def client(limiter):
    app = FastAPI()
    app.add_middleware(AnonymousRateLimitMiddleware, limiter=limiter)
    app.add_middleware(CORSMiddleware, allow_origins=["https://schoolz.example"], allow_methods=["*"], allow_headers=["*"])

    @app.get("/{path:path}")
    async def anything(path: str):
        return {"path": path}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _statuses(client, n: int, path: str = "/schools", **headers) -> list[int]:
    return [(await client.get(path, headers={k.replace("_", "-"): v for k, v in headers.items()})).status_code for _ in range(n)]


async def test_one_address_is_slowed_and_others_are_not(client, clock):
    assert await _statuses(client, 5, fly_client_ip=PUBLIC_A) == [200, 200, 200, 429, 429]
    assert await _statuses(client, 1, fly_client_ip=PUBLIC_B) == [200]
    clock.now += 2
    assert await _statuses(client, 3, fly_client_ip=PUBLIC_A) == [200, 200, 429]


async def test_the_refusal_says_why_and_a_browser_can_read_it(client):
    await _statuses(client, 3, fly_client_ip=PUBLIC_A)
    res = await client.get("/schools", headers={"Fly-Client-IP": PUBLIC_A, "Origin": "https://schoolz.example"})
    assert res.status_code == 429
    assert res.json()["code"] == "rate_limited"
    assert res.headers["retry-after"] == "60"
    assert res.headers["access-control-allow-origin"] == "https://schoolz.example"


async def test_a_forwarded_for_header_does_not_buy_a_fresh_bucket(client):
    statuses = [
        (await client.get("/schools", headers={"Fly-Client-IP": PUBLIC_A, "X-Forwarded-For": f"9.9.9.{i}"})).status_code for i in range(4)
    ]
    assert statuses[-1] == 429


async def test_sign_ins_our_own_network_and_shared_callers_are_not_counted(client):
    assert set(await _statuses(client, 8, fly_client_ip=PUBLIC_A, authorization="Bearer x")) == {200}
    assert set(await _statuses(client, 8, fly_client_ip="fdaa:c3:acbb:a7b::2")) == {200}
    for path in ("/prerender", "/sitemap.xml", "/csp-report", "/health", "/ready"):
        assert set(await _statuses(client, 8, path=path, fly_client_ip=PUBLIC_A)) == {200}


async def test_preflights_are_not_counted(client):
    headers = {"Fly-Client-IP": PUBLIC_A, "Origin": "https://schoolz.example", "Access-Control-Request-Method": "GET"}
    for _ in range(8):
        assert (await client.options("/schools", headers=headers)).status_code == 200
    assert await _statuses(client, 3, fly_client_ip=PUBLIC_A) == [200, 200, 200]


async def test_off_fly_nothing_is_limited(client, monkeypatch):
    monkeypatch.delenv("FLY_MACHINE_ID")
    assert set(await _statuses(client, 8, fly_client_ip=PUBLIC_A)) == {200}


def test_an_ipv6_connection_is_one_address():
    assert bucket_key("2600:1f18:1:2::1") == bucket_key("2600:1f18:1:2:ffff::9") == "2600:1f18:1:2::/64"
    assert bucket_key("2600:1f18:1:3::1") != bucket_key("2600:1f18:1:2::1")
    assert bucket_key("::ffff:8.8.8.8") == "8.8.8.8"
    assert bucket_key("10.0.0.1") is None and bucket_key(None) is None and bucket_key("nonsense") is None


def test_an_address_is_forgotten_once_its_bucket_is_full(limiter, clock):
    limiter.allow("a")
    clock.now += 61
    limiter.allow("b")
    assert set(limiter.buckets) == {"b"}


async def test_the_log_names_the_browser_once_a_minute_and_never_the_address(client, caplog):
    with caplog.at_level(logging.WARNING):
        await _statuses(client, 6, fly_client_ip=PUBLIC_A, user_agent="Crawler in disguise")
    lines = [r for r in caplog.records if r.message == "rate_limited"]
    assert len(lines) == 1
    assert lines[0].__dict__["user_agent"] == "Crawler in disguise"
    assert PUBLIC_A not in str(lines[0].__dict__)


def test_the_app_uses_it_inside_cors():
    order = [m.cls for m in main.app.user_middleware]  # outermost first
    assert order.index(CORSMiddleware) < order.index(AnonymousRateLimitMiddleware)
