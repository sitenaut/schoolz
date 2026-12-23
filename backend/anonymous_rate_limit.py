"""Slows one address that asks the public API for far more than a person can
read, so it can't use up the database connections everyone shares.

On 2026-12-22 a crawler that names itself nowhere (a current desktop Chrome,
a new session for every page) opened about 24,500 pages in twelve hours. Each
API machine has four database connections, and about 2,000 requests, visitors'
included, were answered 503 "busy".

A token bucket per address: BURST requests at once, then PER_SECOND. A page
makes about six, so that is some 95 pages in one go and then 19 a minute. It
is that generous because a whole school, or a phone company, can share one
address, and a flyer sends many families from the school's wifi at once.

Not counted:
- A request with an Authorization header. Accounts and keys have their own
  limits, and imports are bursts by nature. A made-up header gets past this
  too: it is here for careless crawlers, not for an attack.
- A private address: our own scraper rendering pages for search engines, and
  the web app asking for one, over Fly's network.
- /prerender, /sitemap.xml and /csp-report, which nginx asks for on behalf of
  many callers from one address, and the health checks.
- Preflights: CORSMiddleware answers them before this runs.

Addresses live in this process's memory until their bucket refills (at most
five minutes after the last request) and are never logged or stored, as the
privacy page says. Each API machine counts on its own. A crawler spread over
many addresses isn't slowed by this.

On only when deployed: locally every request comes from one Docker address.
"""

import ipaddress
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request

from services.client_ip import client_ip

logger = logging.getLogger(__name__)

BURST = 600
PER_SECOND = 2.0
_SWEEP_EVERY_S = 60
_LOG_EVERY_S = 60
_EXEMPT_PATHS = frozenset({"/prerender", "/sitemap.xml", "/csp-report", "/health", "/ready"})
MESSAGE = "Too many requests from your connection. Try again in a minute."


def bucket_key(address: str | None) -> str | None:
    """Who a request counts against, or None for one that isn't counted. An
    IPv6 connection is handed a whole /64, so it counts as one."""
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_private or ip.is_loopback:
        return None
    if ip.version == 6:
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


@dataclass
class _Bucket:
    tokens: float
    at: float
    logged_at: float | None = None


class Limiter:
    def __init__(self, burst: int = BURST, per_second: float = PER_SECOND, clock: Callable[[], float] = time.monotonic):
        self.burst, self.per_second, self._clock = burst, per_second, clock
        self.buckets: dict[str, _Bucket] = {}
        self._swept_at = clock()

    def _level(self, bucket: _Bucket, now: float) -> float:
        return min(self.burst, bucket.tokens + (now - bucket.at) * self.per_second)

    def _sweep(self, now: float) -> None:
        """Forgets every address whose bucket is full again: the same as one
        never seen."""
        if now - self._swept_at < _SWEEP_EVERY_S:
            return
        self._swept_at = now
        self.buckets = {k: b for k, b in self.buckets.items() if self._level(b, now) < self.burst}

    def allow(self, key: str) -> bool:
        now = self._clock()
        self._sweep(now)
        bucket = self.buckets.setdefault(key, _Bucket(tokens=self.burst, at=now))
        bucket.tokens, bucket.at = self._level(bucket, now), now
        if bucket.tokens < 1:
            return False
        bucket.tokens -= 1
        return True

    def should_log(self, key: str) -> bool:
        """Once a minute per address, so a flood of refusals isn't also a
        flood of log lines."""
        bucket, now = self.buckets[key], self._clock()
        if bucket.logged_at is not None and now - bucket.logged_at < _LOG_EVERY_S:
            return False
        bucket.logged_at = now
        return True


async def _refuse(send) -> None:
    body = json.dumps({"detail": MESSAGE, "code": "rate_limited"}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"retry-after", b"60")]
    await send({"type": "http.response.start", "status": 429, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class AnonymousRateLimitMiddleware:
    def __init__(self, app, limiter: Limiter | None = None):
        self.app = app
        self.limiter = limiter or Limiter()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") in _EXEMPT_PATHS or not os.getenv("FLY_MACHINE_ID"):
            return await self.app(scope, receive, send)
        request = Request(scope)
        key = None if "authorization" in request.headers else bucket_key(client_ip(request))
        if key is None or self.limiter.allow(key):
            return await self.app(scope, receive, send)
        if self.limiter.should_log(key):
            # The browser and how many addresses are active, never the address.
            logger.warning(
                "rate_limited",
                extra={"user_agent": request.headers.get("user-agent", "")[:300], "active_addresses": len(self.limiter.buckets)},
            )
        await _refuse(send)
