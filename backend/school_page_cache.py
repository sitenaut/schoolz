"""A minute's memory for what a school's page asks for: GET /schools/{id} and
the sections under it (today, staff, content, lunch menu, class pages...).

One school page is nine requests at once on a pool of four connections a
machine, so a few dozen families opening the same school together (a flyer, a
post in a parents' group) queued for the database and some got "busy". Now
the first of them does the work and the rest share its answer.

It helps when many people open the same school. It does little against a
crawler that walks a different school every few seconds: that is
anonymous_rate_limit.py's job.

In front of the routes rather than in them, because every one of these routes
looks the school up (routers/schools.py:resolve_school) before its own code
runs, and that lookup already takes a connection.

Only for a plain, anonymous GET:
- A request with a sign-in or an API key reads the database, so an admin sees
  an edit at once and nobody's own layer is ever stored.
- So does a page being rendered for a crawler (AUTOMATED_HEADER). A snapshot
  is kept for days and redone only when the school changes after it was
  taken, so one made from a minute-old answer could miss a change for a week.
- So does anything with a query string: too varied to be worth holding.

Everyone else is at most a minute behind. If the database can't answer, an
answer up to ten minutes old is served instead of an error, never older: a
closing posted this morning must not be hidden behind last night's copy. The
Eastern date is in the key for the same reason.
"""
import asyncio
import os
import re
from datetime import datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from services.i18n import LANG_HEADER, normalize_lang
from services.response_cache import NotCacheable, SingleFlightTTLCache

_LOCAL_TZ = ZoneInfo("America/New_York")
_PATH = re.compile(
    r"/schools/[^/]+"
    r"(/(today|staff|documents|transportation|budget|sacc|lunch-menu|newsletters|content"
    r"|class-years(/\d{4}(/(content|payments))?)?))?"
)


class Answer(NamedTuple):
    status: int
    headers: list[tuple[bytes, bytes]]
    body: bytes
    route: object  # what matched, for the request log


class _Failed(Exception):
    """The route answered 5xx: an older answer is better, if there is one."""

    def __init__(self, answer: Answer):
        super().__init__(f"status {answer.status}")
        self.answer = answer


# 0 turns it off; the test suite does.
CACHE = SingleFlightTTLCache(
    name="school-pages",
    ttl_s=float(os.getenv("SCHOOL_PAGES_CACHE_TTL_S", "60")),
    stale_s=0,
    error_stale_s=600,
    max_total_bytes=24 * 1024 * 1024,
    # Many answers are "[]" or "null": count what holding one really costs.
    sizeof=lambda answer: len(answer.body) + 1024,
)


def _today() -> str:
    return datetime.now(_LOCAL_TZ).date().isoformat()


class SchoolPageCacheMiddleware:
    def __init__(self, app: ASGIApp, automated_header: str):
        self.app = app
        self.automated_header = automated_header

    def _key(self, scope: Scope) -> tuple | None:
        if (
            not CACHE.enabled
            or scope["type"] != "http"
            or scope["method"] != "GET"
            or scope.get("query_string")
            or not _PATH.fullmatch(scope["path"])
        ):
            return None
        headers = Headers(scope=scope)
        if "authorization" in headers or headers.get(self.automated_header):
            return None
        return scope["path"], normalize_lang(headers.get(LANG_HEADER)), _today()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        key = self._key(scope)
        if key is None:
            await self.app(scope, receive, send)
            return
        try:
            answer = await CACHE.get_or_compute(key, lambda: self._ask(scope, key[1]))
        except NotCacheable as exc:
            answer = exc.value
        except _Failed as exc:
            answer = exc.answer
        scope["route"] = answer.route  # main.log_requests reads it
        await send({"type": "http.response.start", "status": answer.status, "headers": list(answer.headers)})
        await send({"type": "http.response.body", "body": answer.body})

    async def _ask(self, scope: Scope, lang: str) -> Answer:
        """Run the route as a request of its own, not as the first visitor's:
        others are waiting on this answer, and that visitor may be gone (and
        their database session closed) before it is ready. It carries only
        the language, so nothing about them can shape what others get."""
        own = {**scope, "headers": [(LANG_HEADER.lower().encode(), lang.encode())], "state": dict(scope.get("state") or {})}
        status, headers, body = 500, [], bytearray()

        async def receive() -> Message:
            await asyncio.Event().wait()  # a GET has no body, and nobody to hang up
            raise AssertionError("unreachable")

        async def send(message: Message) -> None:
            nonlocal status, headers
            if message["type"] == "http.response.start":
                status, headers = message["status"], list(message.get("headers", []))
            elif message["type"] == "http.response.body":
                body.extend(message.get("body", b""))

        try:
            await self.app(own, receive, send)
        finally:
            scope["route"] = own.get("route")  # so a crash is logged under its route
        answer = Answer(status, headers, bytes(body), own.get("route"))
        if status >= 500:
            raise _Failed(answer)
        if status != 200:
            raise NotCacheable(answer)  # "no such school" is an answer, but not one to keep
        return answer
