"""The sites that share a schoolz account (docs/SITES_DESIGN.md): where each
one lives and what its own sign-in may do.

A site's sign-in is a site key (`szs_`), handed over by schoolz in
routers/site_sessions.py. It acts as the person, but only on the routes
listed here: a new signed-in route is refused to every site until someone
adds it, so forgetting costs a feature, never a leak.
"""

import os
import re
from dataclasses import dataclass
from datetime import timedelta

Route = tuple[str, str]

# Every site: who is signed in, and signing out.
_COMMON: frozenset[Route] = frozenset({("GET", "/site-sessions/self"), ("POST", "/site-sessions/self/revoke")})

_SAVED_ANSWERS: frozenset[Route] = frozenset(
    {
        ("GET", "/me/saved-answers"),
        ("PUT", "/me/saved-answers"),
        ("DELETE", "/me/saved-answers"),
        ("POST", "/me/saved-answers/consent"),
        ("DELETE", "/me/saved-answers/consent"),
    }
)
_PROVIDER_PORTAL: frozenset[Route] = frozenset(
    {
        ("GET", "/provider-portal/listings"),
        ("PATCH", "/provider-portal/listings/{service_id}"),
        ("POST", "/provider-portal/listings/{service_id}/confirm"),
        ("GET", "/provider-portal/listings/{service_id}/dates"),
        ("POST", "/provider-portal/listings/{service_id}/dates"),
        ("DELETE", "/provider-portal/listings/{service_id}/dates/{event_id}"),
        ("POST", "/provider-portal/listings/{service_id}/verify"),
        ("POST", "/provider-portal/listings/{service_id}/verify/send"),
        ("POST", "/provider-portal/match"),
        ("GET", "/provider-portal/requests"),
        ("POST", "/provider-portal/requests"),
        ("GET", "/provider-portal/requests/{request_id}"),
        ("PUT", "/provider-portal/requests/{request_id}"),
        ("POST", "/provider-portal/requests/{request_id}/submit"),
        ("POST", "/provider-portal/requests/{request_id}/withdraw"),
    }
)
_CAMP_REMINDERS: frozenset[Route] = frozenset(
    {
        ("GET", "/camps/reminders"),
        ("PUT", "/camps/reminders/{service_id}"),
        ("DELETE", "/camps/reminders/{service_id}"),
    }
)


@dataclass(frozen=True)
class Site:
    key: str
    origin: str
    local_origin: str
    routes: frozenset[Route]
    # A sign-in ends this long after it was last used.
    idle: timedelta
    # Whether the site answers at its own address in prod yet. Until then
    # nothing in prod can sign in to it; the local stack always can.
    live: bool


# Eventz has no sign-in, so it isn't here.
SITES: dict[str, Site] = {
    site.key: site
    for site in (
        Site(
            key="localz",
            origin="https://localz.sitenaut.com",
            local_origin="http://localz.localhost:5173",
            # Camp reminders until Campz takes the camp pages (docs/SITES_DESIGN.md, step 3).
            routes=_COMMON | _SAVED_ANSWERS | _PROVIDER_PORTAL | _CAMP_REMINDERS,
            idle=timedelta(days=90),
            live=True,
        ),
        Site(
            key="campz",
            origin="https://campz.sitenaut.com",
            local_origin="http://campz.localhost:5173",
            routes=_COMMON | _CAMP_REMINDERS,
            idle=timedelta(days=90),
            live=False,
        ),
    )
}

_LOCALZ_PAGE = re.compile(r"^(/(?:es|zh|ko|hi))?/localz(?=/|$)(.*)$")


def is_localz_page(path: str) -> bool:
    """Whether `path` is one of Localz's pages, whatever its language."""
    return bool(_LOCALZ_PAGE.match(path))


def localz_moved() -> bool:
    """Whether Localz's pages are at its own address. Only ever in prod: the
    local stack keeps them under /localz unless it is told otherwise."""
    from auth import is_deployed  # auth imports this module

    return is_deployed() and SITES["localz"].live


def page_url(path: str) -> str:
    """The public address of a page, for an email, a chat answer, a sitemap or
    a render. Pages keep one name inside the API (`/localz/food`), which is
    also what visits and stored crawler pages are filed under; the web app
    does the same (frontend/src/lib/sites.ts:hrefFor)."""
    match = _LOCALZ_PAGE.match(path)
    if match and localz_moved():
        lang, rest = match[1] or "", match[2]
        return SITES["localz"].origin + (lang + rest or "/")
    return os.getenv("PUBLIC_WEB_URL", "http://localhost:5173").rstrip("/") + path
