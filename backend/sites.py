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

# Where a site's pages sit among the names every page has inside the app and
# the API, narrowest first: the camp pages are Localz's until Campz takes them.
# The web app does the same (frontend/src/lib/sites.ts:AREAS).
_AREAS: tuple[tuple[str, str], ...] = (("campz", "/localz/camps"), ("localz", "/localz"))
_LANG = re.compile(r"^/(?:es|zh|ko|hi)(?=/|$)")


def _moved(key: str) -> bool:
    """Whether a site's pages are at its own address. Only ever in prod: the
    local stack keeps them under schoolz unless it is told otherwise."""
    from auth import is_deployed  # auth imports this module

    return is_deployed() and SITES[key].live


def _placed(path: str) -> tuple[str, str]:
    """The site a page is on, and its path there."""
    match = _LANG.match(path)
    lang = match[0] if match else ""
    bare = path[len(lang) :]
    for key, root in _AREAS:
        if (bare == root or bare.startswith(root + "/")) and _moved(key):
            return key, lang + bare[len(root) :] or "/"
    return "schoolz", path


def site_of(path: str) -> str:
    """The site whose address `path` is at ("schoolz", "localz", "campz")."""
    return _placed(path)[0]


def page_url(path: str) -> str:
    """The public address of a page, for an email, a chat answer, a sitemap or
    a render. Pages keep one name inside the API (`/localz/food`), which is
    also what visits and stored crawler pages are filed under; the web app
    does the same (frontend/src/lib/sites.ts:hrefFor)."""
    key, address = _placed(path)
    if key != "schoolz":
        return SITES[key].origin + address
    return os.getenv("PUBLIC_WEB_URL", "http://localhost:5173").rstrip("/") + address


def listing_path(listing_id: str, *, is_camp: bool) -> str:
    """The page of one Localz listing. A summer camp's is Campz's once Campz
    has moved, and a name of its own is what says so."""
    return f"/localz/camps/r/{listing_id}" if is_camp and _moved("campz") else f"/localz/r/{listing_id}"


def camps_site_name() -> str:
    """What to call the site with the camp pages, in an email."""
    return "Campz" if _moved("campz") else "Localz"
