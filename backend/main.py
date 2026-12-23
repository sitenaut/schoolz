import logging
import os
import re
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from mcp.server.fastmcp import FastMCP
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from logging_config import setup_logging

setup_logging()

# The API process bills its Anthropic calls to its own key. What runs here was
# started by a person (a run-now, an on-demand translation, the kids view, a
# submission review), so a spend cap on it must not be able to stop the
# unattended scans in the scheduler, or the other way round. Swapped here,
# before the imports below, because several services read the key at import.
if os.getenv("ANTHROPIC_API_KEY_INTERACTIVE"):
    os.environ["ANTHROPIC_API_KEY"] = os.environ["ANTHROPIC_API_KEY_INTERACTIVE"]

import anonymous_rate_limit  # noqa: E402
import database  # noqa: E402
import import_size_limit  # noqa: E402
import models  # noqa: F401,E402  (register tables with Base.metadata)
import observability  # noqa: E402
import request_context  # noqa: E402
import scheduler.jobs  # noqa: F401,E402  (populate the job registry in this process too - needed for run-now)
import school_page_cache  # noqa: E402
import security_headers  # noqa: E402
import telemetry  # noqa: E402
from auth import check_deployed_auth_mode, is_deployed, prewarm_supabase_jwks, seed_admin  # noqa: E402
from routers import admin_api_keys as admin_api_keys_router  # noqa: E402
from routers import admin_audit as admin_audit_router  # noqa: E402
from routers import admin_budget as admin_budget_router  # noqa: E402
from routers import admin_chatbot as admin_chatbot_router  # noqa: E402
from routers import admin_config as admin_config_router  # noqa: E402
from routers import admin_resources as admin_resources_router  # noqa: E402
from routers import admin_secret_requests as admin_secret_requests_router  # noqa: E402
from routers import admin_users as admin_users_router  # noqa: E402
from routers import analytics as analytics_router  # noqa: E402
from routers import auth as auth_router  # noqa: E402
from routers import bucket3 as bucket3_router  # noqa: E402
from routers import budgets as budgets_router  # noqa: E402
from routers import calendar as calendar_router  # noqa: E402
from routers import camps as camps_router  # noqa: E402
from routers import capture_devices as capture_devices_router  # noqa: E402
from routers import chat as chat_router  # noqa: E402
from routers import checks as checks_router  # noqa: E402
from routers import class_years as class_years_router  # noqa: E402
from routers import community_submissions as community_submissions_router  # noqa: E402
from routers import contact_messages as contact_messages_router  # noqa: E402
from routers import csp_report as csp_report_router  # noqa: E402
from routers import data_audit as data_audit_router  # noqa: E402
from routers import directory as directory_router  # noqa: E402
from routers import districts as districts_router  # noqa: E402
from routers import email_scanners as email_scanners_router  # noqa: E402
from routers import family as family_router  # noqa: E402
from routers import family_connections as family_connections_router  # noqa: E402
from routers import family_feed as family_feed_router  # noqa: E402
from routers import gmail as gmail_router  # noqa: E402
from routers import health as health_router  # noqa: E402
from routers import invites as invites_router  # noqa: E402
from routers import local_events as local_events_router  # noqa: E402
from routers import notifications as notifications_router  # noqa: E402
from routers import provider_portal as provider_portal_router  # noqa: E402
from routers import resources as resources_router  # noqa: E402
from routers import saved_profile as saved_profile_router  # noqa: E402
from routers import scheduled_jobs as scheduled_jobs_router  # noqa: E402
from routers import school_emails as school_emails_router  # noqa: E402
from routers import schools as schools_router  # noqa: E402
from routers import scraper as scraper_router  # noqa: E402
from routers import seasonal_attractions as seasonal_attractions_router  # noqa: E402
from routers import seasonal_guides as seasonal_guides_router  # noqa: E402
from routers import seo as seo_router  # noqa: E402
from routers import site_sessions as site_sessions_router  # noqa: E402
from routers import smore_newsletters as smore_newsletters_router  # noqa: E402
from routers import specials as specials_router  # noqa: E402
from routers import student_accounts as student_accounts_router  # noqa: E402
from routers import students as students_router  # noqa: E402
from routers import survey as survey_router  # noqa: E402
from services import audit  # noqa: E402
from services.i18n import LANG_HEADER, normalize_lang  # noqa: E402
from settings import check_settings  # noqa: E402

logger = logging.getLogger(__name__)

_DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:3000",
    # Local compose's own container-network origin for the frontend - the
    # scraper renders http://frontend:3000/... (not localhost:5173, which
    # only resolves on the host) when prerendering a page for a crawler
    # (services/prerender.py), so its browser's fetches carry this as
    # their Origin. Never sent by a real browser, in prod or locally, so
    # harmless to always allow.
    "http://frontend:3000",
]
_ALLOWED_ORIGIN_REGEX = r"^https://([a-zA-Z0-9-]+\.)*sitenaut\.com$|^http://localhost(:\d+)?$"
_SKIP_LOG_PATHS = {"/health", "/ready"}

telemetry.setup_telemetry("schoolz-api")
telemetry.instrument_sqlalchemy_engine(database.engine)

# Set on the first non-health request this process handles - a Fly machine
# with min_machines_running=0 pays a cold-start tax on whoever wakes it.
_first_request_seen = False
_process_started_at = time.monotonic()


# Set once app/mcp_server are built below - referenced (not called) here,
# so definition order is fine as long as it's set before the app actually
# starts serving (lifespan runs long after module-level code finishes).
_mcp: FastMCP | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    check_settings("api")
    check_deployed_auth_mode()
    prewarm_supabase_jwks()
    await seed_admin()
    assert _mcp is not None, "mcp_server must be mounted before the app starts"
    # The MCP session manager needs its own lifespan running for the
    # Streamable HTTP transport to work - mounting the sub-app alone
    # doesn't trigger it, since Starlette doesn't propagate lifespan into
    # mounted sub-apps automatically.
    async with _mcp.session_manager.run():
        yield
    telemetry.shutdown_telemetry()


# The interactive docs and the schema are for local work only: in prod they
# hand anyone a map of every admin route and its parameters.
_api_docs = not is_deployed()
app = FastAPI(
    title="schoolz-api",
    lifespan=lifespan,
    docs_url="/docs" if _api_docs else None,
    redoc_url="/redoc" if _api_docs else None,
    openapi_url="/openapi.json" if _api_docs else None,
)
FastAPIInstrumentor.instrument_app(app, excluded_urls="/health$,/ready$")

# Set by the frontend on every API call a page makes while it is being
# rendered for a crawler, or loaded by one (frontend/src/api.ts).
AUTOMATED_HEADER = "X-Schoolz-Automated"

# Innermost: a stored answer still gets this request's own CORS headers, log
# line and count against the request limit.
app.add_middleware(school_page_cache.SchoolPageCacheMiddleware, automated_header=AUTOMATED_HEADER)
# Before the rest, so it sits inside CORS (a browser can read the 413) and still
# answers before routing reads the body (import_size_limit.py says why).
app.add_middleware(import_size_limit.ImportSizeLimitMiddleware)
# Inside CORS too, so a browser can read the 429 and preflights aren't counted.
app.add_middleware(anonymous_rate_limit.AnonymousRateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in (os.getenv("PUBLIC_WEB_URL"),) if o] + _DEFAULT_ALLOWED_ORIGINS,
    allow_origin_regex=_ALLOWED_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
    # Every GET currently sends Content-Type: application/json (see
    # apiFetch), which makes it a non-simple request and forces a preflight
    # - and Faro's traceparent header will too, once RUM ships. Browsers
    # cap how long they'll actually honor this (Chrome: 2h), but it still
    # cuts down repeat preflights within a session.
    max_age=86400,
)
app.add_middleware(security_headers.SecurityHeadersMiddleware)


def _loggable_path(request: Request) -> str:
    """The request path with any credential in it (an invite token, a
    device-flow code) replaced by its parameter name, for the log line and
    the request span. Logged raw, a pending guardian invite's token sat in
    Loki for anyone with log access to accept. The route template is logged
    beside it anyway."""
    path = request.url.path
    for name, value in (request.scope.get("path_params") or {}).items():
        if name in audit.SECRET_PATH_PARAMS and value:
            path = path.replace(str(value), f":{name}")
    if path != request.url.path:
        # The instrumentor recorded the raw URL before routing knew which
        # segment was the token.
        span = trace.get_current_span()
        span.set_attribute("http.target", path)
        span.set_attribute("url.path", path)
        span.set_attribute("http.url", str(request.url).replace(request.url.path, path, 1).split("?", 1)[0])
    return path


# The routes scripts/build_grafana_alerts.py:INTERACTIVE leaves out of the
# latency SLO, slow by design. Keep the two in step.
_NOT_INTERACTIVE = re.compile(r"^(/prerender|/health|(/chat|/admin|/scraper|/scheduled-jobs).*)$")
# Routes only a program asks for: search engines fetch the sitemap, a
# crawler's page comes from /prerender, and the family feed is read by an app
# the family connected (billz polls it hourly). Counted as visitors, the
# sitemap and the feed were about half of the SLO's slow requests.
_AUTOMATED_CLIENT_ROUTES = frozenset({"/sitemap.xml", "/family/feed", "/prerender"})


def request_traffic(request: Request, route_path: str | None) -> str:
    """Whether a person was waiting on this request: "automated" for the API
    calls of a page rendered for a crawler, a route only programs ask for, or
    a script holding an API key; otherwise "visitor". Both the latency SLO's
    histogram and every http_request log line carry it: without it in the
    logs, a slow request could not be told apart from a crawler's (2026-11-26)."""
    if (
        request.headers.get(AUTOMATED_HEADER)
        or route_path in _AUTOMATED_CLIENT_ROUTES
        or getattr(request.state, "api_key_id", None)
    ):
        return "automated"
    return "visitor"


def record_interactive_get(request: Request, route_path: str | None, duration_s: float) -> None:
    """The latency SLO's measurement: a GET a page makes, labelled by whether
    a person was waiting on it. A request no route matched counts, as it does
    in the instrumentation's histogram."""
    if request.method != "GET" or _NOT_INTERACTIVE.match(route_path or ""):
        return
    observability.interactive_get_seconds.record(duration_s, {"traffic": request_traffic(request, route_path)})


@app.middleware("http")
async def log_requests(request: Request, call_next):
    if request.url.path in _SKIP_LOG_PATHS:
        return await call_next(request)

    global _first_request_seen
    is_cold_start = not _first_request_seen
    _first_request_seen = True

    start = time.perf_counter()
    try:
        response = await call_next(request)
        logged_path = _loggable_path(request)
    except Exception as exc:
        # An unhandled exception never reaches the http_request line below,
        # so a crashed request was missing from every request count and
        # search. Write its line here - status 500, at ERROR, with the
        # exception type - then let it propagate to the error handler.
        route = request.scope.get("route")
        record_interactive_get(request, route.path if route else None, time.perf_counter() - start)
        logger.error(
            "http_request",
            extra={
                "method": request.method,
                "path": _loggable_path(request),
                "route": route.path if route else None,
                "status": 500,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "user_id": getattr(request.state, "user_id", None),
                "authed": getattr(request.state, "user_id", None) is not None,
                "api_key_id": getattr(request.state, "api_key_id", None),
                "traffic": request_traffic(request, route.path if route else None),
                "exception": type(exc).__name__,
            },
        )
        raise
    duration = time.perf_counter() - start

    route = request.scope.get("route")
    route_path = route.path if route else None
    record_interactive_get(request, route_path, duration)

    if is_cold_start:
        span = trace.get_current_span()
        span.set_attribute("app.cold_start", True)
        observability.cold_start_requests_total.add(1)
        logger.info(
            "cold_start_request",
            extra={"uptime_ms": round((time.monotonic() - _process_started_at) * 1000, 1)},
        )

    # user_id/authed are set by the auth dependencies in auth.py when a
    # request actually resolved a user. Without them there was no way to
    # tell an authenticated request from an anonymous one in the logs -
    # which is the first question worth asking about a bug a visitor only
    # hits while logged in (see the 2026-09-15 auth stall). `lang` is there
    # because a page in another language does more work than the English one,
    # and `traffic` says whether a person was waiting (request_traffic).
    user_id = getattr(request.state, "user_id", None)
    logger.info(
        "http_request",
        extra={
            "method": request.method,
            "path": logged_path,
            "route": route_path,
            "status": response.status_code,
            "duration_ms": round(duration * 1000, 1),
            "user_id": user_id,
            "authed": user_id is not None,
            "api_key_id": getattr(request.state, "api_key_id", None),
            "lang": normalize_lang(request.headers.get(LANG_HEADER) or request.query_params.get("lang")),
            "traffic": request_traffic(request, route_path),
        },
    )
    return response


# Inside the request-id middleware (it records the id) and outside routing
# (it reads the matched route once the app has answered).
app.add_middleware(audit.AuditMiddleware)

# After every other middleware, so it is the outermost: the ID is set before
# log_requests runs and is on every response, errors included.
request_context.install(app)

app.include_router(health_router.router)
app.include_router(csp_report_router.router)
app.include_router(admin_config_router.router)
app.include_router(admin_budget_router.router)
app.include_router(budgets_router.router)
app.include_router(admin_users_router.router)
app.include_router(admin_audit_router.router)
app.include_router(admin_api_keys_router.router)
app.include_router(admin_api_keys_router.device_router)
app.include_router(capture_devices_router.router)
app.include_router(family_connections_router.router)
app.include_router(family_connections_router.device_router)
app.include_router(site_sessions_router.router)
app.include_router(admin_secret_requests_router.router)
app.include_router(auth_router.router)
app.include_router(scraper_router.router)
app.include_router(students_router.router)
app.include_router(specials_router.router)
app.include_router(bucket3_router.router)
app.include_router(family_router.router)
app.include_router(family_feed_router.router)
app.include_router(student_accounts_router.router)
app.include_router(invites_router.router)
app.include_router(notifications_router.router)
app.include_router(contact_messages_router.router)
app.include_router(gmail_router.router)
app.include_router(email_scanners_router.router)
app.include_router(scheduled_jobs_router.router)
app.include_router(school_emails_router.router)
app.include_router(smore_newsletters_router.router)
app.include_router(schools_router.router)
app.include_router(class_years_router.router)
app.include_router(districts_router.router)
app.include_router(directory_router.router)
app.include_router(calendar_router.router)
app.include_router(local_events_router.router)
app.include_router(camps_router.router)
app.include_router(resources_router.router)
app.include_router(saved_profile_router.router)
app.include_router(provider_portal_router.router)
app.include_router(admin_resources_router.router)
app.include_router(seasonal_guides_router.router)
app.include_router(seasonal_attractions_router.router)
app.include_router(community_submissions_router.router)
app.include_router(seo_router.router)
app.include_router(survey_router.router)
app.include_router(analytics_router.router)
app.include_router(chat_router.router)
app.include_router(admin_chatbot_router.router)
app.include_router(checks_router.router)
app.include_router(data_audit_router.router)
app.include_router(data_audit_router.public_router)

from mcp_server import build_mcp_server  # noqa: E402

_built_mcp = _mcp = build_mcp_server(app)
app.mount("/mcp", _built_mcp.streamable_http_app())
# The chat router (routers/chat.py) reads this at request time rather than
# importing _mcp directly - chat_router is imported, and its router
# included, before _mcp exists (routers are wired up before the MCP server
# is built), so a module-level import would be a circular/order problem.
# Request-time access via app.state sidesteps that entirely.
app.state.mcp = _mcp
