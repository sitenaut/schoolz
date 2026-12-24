"""MCP server exposing schoolz's public, no-auth endpoints as remote tools.

Mounted directly into this same FastAPI app (see main.py) at `/mcp`, using
the Streamable HTTP transport - so the public endpoint is just
`https://schoolz-api.sitenaut.com/mcp`, no separate service to deploy and
nothing for a user to install. That's a deliberate choice: Claude, Gemini,
and ChatGPT are all converging on remote MCP (a URL added in a Connectors
setting) as the way regular people use MCP, as opposed to a local stdio
server that needs Python installed and a config file hand-edited - and
"make this easy for actual people to use" was the whole point of building
this.

Every tool here maps to an endpoint that requires no login at all - see
CLAUDE.md's "Access model" section: schools, districts, calendar, and
Smore-newsletter data are all public/bookmarkable by design. This module
adds no auth of its own and calls straight through to this same app's own
route handlers via an in-process ASGI transport (httpx.ASGITransport) -
not a real network request to itself, so there's no self-inflicted
network hop, no extra latency, and no dependency on this app's own public
hostname resolving back to itself.

Deliberately excluded: every admin-only endpoint (creating/editing a
School/District/SmoreNewsletter, any `run-now` scan trigger, `/scheduled-
jobs`) and everything under the authenticated-guardian layer (students,
invites, notifications, account settings, Gmail). Those need real
credentials this server never asks for or holds - see the "Access model"
section of the repo's CLAUDE.md for the three-tier split this mirrors.

One exception to the read-only posture: `submit_community_content`, which
wraps schoolz's public `POST /submissions` endpoint. It's included on
purpose - when a lookup tool comes back empty, its result carries a `note`
telling the caller (an LLM like Claude/Gemini/ChatGPT reached via MCP)
that the missing information is a genuine, fixable gap: ask the school to
publish it, or submit a link to something that already covers it. This
tool is the "submit a link" half of that loop. Nothing it submits goes
live automatically - every submission lands as "pending" for a schoolz
admin to review, the same as a submission through the website's own
/contact page. Unlike every other tool, this one validates an arbitrary
*external* URL, so it uses a real network client, not the in-process one.
"""

import json
import os
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from request_context import caller_ip_var
from resources.categories import CATEGORIES
from routers.resources import NJ_COUNTIES
from routers.seasonal_guides import today_et
from services.app_help import app_help
from services.chat_search_words import STOPWORDS, search_terms
from services.public_url import check_public_page
from services.school_today import classify_day, local_date, other_grades_only
from sites import listing_path, page_url


def _env_list(name: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, "").split(",") if v.strip()]


# Host headers the MCP transport accepts (see build_mcp_server). Fly's own
# name plus the public API name; localhost for the local stack.
_MCP_ALLOWED_HOSTS: list[str] = sorted(
    {
        "schoolz-api.sitenaut.com",
        "schoolz-api.fly.dev",
        "localhost:*",
        "127.0.0.1:*",
        "[::1]:*",
        *([urlsplit(os.environ["PUBLIC_API_URL"]).netloc] if os.getenv("PUBLIC_API_URL") else []),
        *_env_list("MCP_ALLOWED_HOSTS"),
    }
)
# Checked only when a request carries an Origin (a browser); connectors such
# as Claude's call server to server and send none.
_MCP_ALLOWED_ORIGINS: list[str] = sorted(
    {
        "https://schoolz.sitenaut.com",
        "https://claude.ai",
        "http://localhost:*",
        "http://127.0.0.1:*",
        *([os.environ["PUBLIC_WEB_URL"].rstrip("/")] if os.getenv("PUBLIC_WEB_URL") else []),
        *_env_list("MCP_ALLOWED_ORIGINS"),
    }
)


def _is_empty(data: Any) -> bool:
    return data is None or data == []


# Same rule as services/rotation_day.py - kept local because this module
# reaches the app only through its HTTP routes. "Day 3", "Day C", "C Day".
_ROTATION_TITLE_RE = re.compile(r"^\s*(?:day\s+(?:\d|(?-i:[A-L]))|(?-i:[A-L])\s+day)\s*$", re.I)

_SCHOOL_PATH_RE = re.compile(r"^/schools/([^/?]+)")
# Words that don't tell schools apart, dropped when matching a guessed slug to names.
_GENERIC_SCHOOL_WORDS = {"school", "schools", "elementary", "middle", "high", "es", "ms", "hs", "the", "of", "and"}


def _name_words(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if w and w not in _GENERIC_SCHOOL_WORDS}


def _town(address: str | None) -> str | None:
    """"1 Main St, Cherry Hill, NJ 08002" -> "Cherry Hill"."""
    parts = [p.strip() for p in (address or "").split(",")]
    return parts[-2] if len(parts) >= 3 else None


# The same day goes by several names in calendars ("EARLY DISMISSAL",
# "Half Day", "Single Session"); a search for one also runs the others.
# Same family as services/school_status.py:EARLY_RE.
_HALF_DAY_TERMS = ("early dismissal", "half day", "single session")

# Calendar items one tool call returns at most (about 18k tokens on prod data).
_MAX_CALENDAR_ITEMS = 80

# What list_schools returns per school: enough to pick one and call its tools.
_SCHOOL_DIRECTORY_FIELDS = ("id", "slug", "name", "short_name", "school_type", "address", "district_id")


_DAY_EFFECTS = {
    "closed": "no school",
    "early_dismissal": "early dismissal",
    "delayed": "delayed opening",
    "open": "none - not a closing, the school day runs as usual",
}


def _with_day_effect(items: list[Any]) -> list[Any]:
    """Says on each calendar item whether it changes the school day, by the
    same rules as the Today view (school_today.classify_day). Haiku read
    "Board of Education Election Day" as a closing and told a parent there
    was no school; the item itself now says it isn't one."""
    return [
        {**i, "day_effect": _DAY_EFFECTS[classify_day([str(i.get("title") or "")])[0]]} if isinstance(i, dict) else i
        for i in items
    ]


def _days_covered(item: dict) -> list[date]:
    """school_today._item_date_range for a /calendar row: an all-day item's
    end_date is the exclusive day after its last day."""
    try:
        start = local_date(datetime.fromisoformat(str(item["start_date"])))
        end = local_date(datetime.fromisoformat(str(item["end_date"]))) if item.get("end_date") else start
    except (KeyError, ValueError):
        return []
    if item.get("is_all_day") and item.get("end_date"):
        end -= timedelta(days=1)
    return [start + timedelta(days=n) for n in range(max((end - start).days, 0) + 1)]


# How many listings one search_resources call answers with, and how many it
# looks through to pick them: /resources/search sorts by name, not by how well
# a listing fits, so the first ten for "senior" were an Adult Day Center and
# Benefits Counseling, with every "Senior Center" further down.
_RESOURCE_RESULTS = 10
_RESOURCE_POOL = 50
_RESOURCE_MAX_TERMS = 4
# NJ 211 publishes some shelters with a street address, so address_kind doesn't
# catch them. A chat answer is no place to volunteer where someone is hiding.
_HIDDEN_SHELTER_RE = re.compile(r"\bsafe ?house\b|\b(domestic violence|battered)\b[^.]*\bshelter\b|\bshelter\b[^.]*\b(domestic violence|battered)\b", re.I)

# A seasonal attraction row runs about 1 KB (every open night, coordinates,
# ids), and an unfiltered call in November matched 142 of them: 184k
# characters, which the chat re-sends to the model on every later round and
# turn. find_seasonal_attractions returns what an answer uses, with only the
# next few open nights, up to a budget, and says how to narrow the rest.
_ATTRACTION_BUDGET_CHARS = 18_000
_ATTRACTION_NEXT_NIGHTS = 6
_ATTRACTION_NOTE_CHARS = 240
_ATTRACTION_FIELDS = ("season", "kind", "name", "venue", "town", "address", "url", "ticket_url",
                      "starts_on", "ends_on", "schedule", "price", "ages", "note")


def _compact_attraction(row: dict, day: str) -> dict:
    out = {k: row[k] for k in _ATTRACTION_FIELDS if row.get(k) is not None}
    if "note" in out:
        out["note"] = out["note"][:_ATTRACTION_NOTE_CHARS]
    # Null is an answer for these two (scare level unknown, "select nights").
    out["scare_level"] = row.get("scare_level")
    out["open_on_day"] = row.get("open_on_day")
    if row.get("open_dates") is not None:
        out["open_dates"] = [d for d in row["open_dates"] if d >= day][:_ATTRACTION_NEXT_NIGHTS]
    return out


def _resource_item(r: dict) -> dict:
    """A listing as the model sees it. A confidential one has no address to
    pass on (routers/resources.py never sends it)."""
    hidden = r.get("location_confidential") or _HIDDEN_SHELTER_RE.search(f"{r['name']}. {r.get('description') or ''}")
    where = "Location shared after you call" if hidden else r.get("address")
    city = None if hidden else r.get("city")
    if where and city and city.lower() not in where.lower():
        where = f"{where}, {city}"
    item = {
        "name": r["name"],
        "organization": r.get("organization_name"),
        "description": (r.get("description") or "")[:240] or None,
        "phone": r.get("phone"),
        "where": where,
        "hours": r.get("hours_text"),
        "statewide": r.get("statewide") or None,
        "delivery": r.get("delivery"),
        "temporarily_closed": r.get("closure"),
        "url": page_url(listing_path(r["id"], is_camp=bool(r.get("is_camp")))),
    }
    return {k: v for k, v in item.items() if v is not None}


def _resource_fit(r: dict, terms: list[str]) -> int:
    """How much a listing's own name is about the search: the name itself,
    then its organization's, then only its description."""
    name, org = r["name"].lower(), (r.get("organization_name") or "").lower()
    return -sum(2 if t in name else 1 if t in org else 0 for t in terms)


def _finalize(data: Any) -> Any:
    """The very last transform on every tool's return value, right before
    it goes back to the MCP client.

    The MCP SDK's own result-serialization (`_convert_to_content` in
    mcp.server.fastmcp.server) special-cases a bare top-level list: instead
    of one JSON blob, it splits it into one separate text content block
    *per item* (confirmed: a 28-school list_schools call came back as 28
    content blocks, not one array). A spec-following client is supposed to
    read every block, but plenty of real integrations reasonably assume
    "the result is content[0]" - which would silently show just the first
    school and drop the other 27, with nothing telling the caller that
    happened. Wrapping any list result in a single object sidesteps the
    SDK's special case entirely, so this doesn't depend on how carefully
    any particular client (or client version) is written.
    """
    if isinstance(data, list):
        return {"count": len(data), "items": data}
    return data


def _gap_note(subject: str, name: str, *, submittable: bool = True) -> str:
    """The advocacy nudge attached whenever a tool comes back with nothing.

    schoolz's entire model is that public school information should be
    freely accessible - when it isn't yet, the fix is either the school
    publishing it or a parent handing schoolz a link to something that
    already exists (a Smore newsletter, a handbook, a flier). This is
    written as guidance TO the calling chat app (Claude/Gemini/ChatGPT),
    not just to a human reading it - it names the concrete next actions
    (ask the school, or submit a link) so an assistant surfacing this to a
    parent can act on it directly rather than just reporting "no data."
    """
    possessive = f"{name}'" if name.endswith("s") else f"{name}'s"
    note = (
        f"{subject.capitalize()} is not currently available for {name} in schoolz. This isn't a dead end - "
        f"it usually means the school hasn't published this anywhere schoolz can find yet, most often because it has no "
        f"tracked Smore newsletter (schoolz's richest source for school-specific content). "
    )
    if submittable:
        note += (
            f"Two things actually move this forward: (1) ask {possessive} principal or front office to publish this "
            "information on their website or in their newsletter, and mention that schoolz can pick it up automatically "
            "once it's public; (2) if you already have a link to something that covers this (a Smore newsletter, a "
            "handbook, a flier, a webpage), submit it with the submit_community_content tool, or at "
            "https://schoolz.sitenaut.com/contact - a schoolz admin reviews every submission before it goes live. "
            "If you're an assistant relaying this to a parent: surface both options, don't just report the absence."
        )
    else:
        note += (
            "This particular data comes from the district's own configuration rather than a community submission, so "
            "the most effective ask is to the district's own office for this department, and flagging the gap to a "
            "schoolz admin so it can be added to that district's tracked sources."
        )
    return note


def _with_gap_note(data: Any, subject: str, name: str, *, submittable: bool = True) -> Any:
    """Wrap a result with an advocacy note only when it's actually empty.

    A populated result is returned exactly as the API sent it - the note
    only appears when there's something worth nudging about, so a normal
    lookup's shape never changes.
    """
    if isinstance(data, dict) and "error" in data:
        return data
    if not _is_empty(data):
        return data
    return {"result": data, "note": _gap_note(subject, name, submittable=submittable)}


# Words that don't tell districts apart ("Cherry Hill Public Schools" -> cherry, hill).
_GENERIC_DISTRICT_WORDS = {"school", "schools", "district", "public", "the", "of", "and", "board", "education", "nj"}
# Words a visitor adds or leaves off ("Cherry Hill Township"): matched as said
# first, then without them.
_SOFT_DISTRICT_WORDS = {"township", "borough", "city", "regional"}
# A school's type, dropped as a last try for a school schoolz doesn't track
# ("Moorestown High" -> Moorestown's district).
_SCHOOL_TYPE_WORDS = {"high", "middle", "elementary", "intermediate", "primary", "junior", "senior", "hs", "ms", "es"}
# The state's own spellings ("Alloway Twp School District").
_DISTRICT_WORD_FORMS = {"twp": "township", "boro": "borough", "mt": "mount", "reg": "regional", "voc": "vocational", "tech": "technical"}


def _district_words(text: str, *, soft: bool = False) -> set[str]:
    words = {_DISTRICT_WORD_FORMS.get(w, w) for w in re.split(r"[^a-z0-9]+", text.lower()) if w}
    return words - _GENERIC_DISTRICT_WORDS - (_SOFT_DISTRICT_WORDS if soft else set())


def _match_districts(ref: str, districts: list[dict]) -> list[dict]:
    """The budget index's districts that `ref` names: every distinctive word of
    it in the district's name, as said, then without township/borough/city.
    A district named by exactly those words beats a longer name ("Medford" is
    Medford Township, not Medford Lakes)."""
    strict = _district_words(ref)
    matches = [d for d in districts if strict and strict <= _district_words(d["name"])]
    loose = _district_words(ref, soft=True)
    if not matches:
        matches = [d for d in districts if loose and loose <= _district_words(d["name"], soft=True)]
    exact = [d for d in matches if _district_words(d["name"], soft=True) == loose]
    return exact if len(exact) == 1 else matches


def _prior_year(year: str) -> str:
    """"2026-27" -> "2025-26"."""
    start, end = year.split("-")
    return f"{int(start) - 1}-{(int(end) - 1) % 100:02d}"


AID_CATEGORIES = {
    "equalization": "Equalization aid",
    "special_education": "Special education aid",
    "transportation": "Transportation aid",
    "security": "Security aid",
    "educational_adequacy": "Educational adequacy aid",
    "school_choice": "School choice aid",
    "vocational_expansion": "Vocational expansion stabilization aid",
    "military_impact": "Military impact aid",
}


def _money(n: float) -> str:
    """Millions the way the budget page shows them, read aloud: "$165.9 million"."""
    return f"${n / 1_000_000:,.1f} million" if abs(n) >= 1_000_000 else f"${n:,.0f}"


def _pct(n: float) -> str:
    return f"{n:+.1f}%"


def _ratio(n: float) -> str:
    return f"{n:.1f}"


def _budget_answer(b: dict, page_url: str) -> dict:
    """GET /budgets/{slug} put the way the district's page puts it: each figure
    with its years and the page's own explanation, and the county and state
    medians only where the page shows them (a comparable district). Dollars
    come formatted so a model never has to read a raw 9-digit number."""
    year = b["budget_year"]
    prior = _prior_year(year)

    def medians(key: str, fmt) -> dict:
        m = (b.get("medians") or {}).get(key) or {}
        out = {}
        if b.get("comparable") and m.get("county") is not None and b.get("county"):
            out[f"{b['county']} County median"] = fmt(m["county"])
        if b.get("comparable") and m.get("state") is not None:
            out["New Jersey median"] = fmt(m["state"])
        return out

    def from_to(start: float, end: float, start_year: str = prior, end_year: str = year, *,
                fmt=_money, median_key: str | None = None, change: str | None = None, **extra) -> dict:
        row = {start_year: fmt(start), end_year: fmt(end)}
        if change or start:
            row["change"] = change or _pct((end - start) / start * 100)
        if median_key and (m := medians(median_key, _pct)):
            row["medians_of_the_change"] = m
        return {**row, **extra}

    answer: dict[str, Any] = {
        "district": b["name"],
        "county": b.get("county"),
        "budget_year": year,
        "page": page_url,
        "about": (
            "District-wide figures from New Jersey Department of Education files: every school in the district shares "
            "them. A figure missing here isn't published for this district, or isn't comparable with other districts'. "
            "Answer what was asked; for a general question give spending, the tax levy and state aid, and link the page "
            "for the rest. Put a median beside its figure ('up 6.2%; Gloucester County median +4.3%') without "
            "characterizing the difference, and never rank districts or call a budget high, low, good or bad."
        ),
    }
    spending = None
    if None not in (b.get("benefits_prior"), b.get("other_spending_prior"), b.get("benefits_budget"), b.get("other_spending_budget")):
        spending = b["benefits_budget"] + b["other_spending_budget"]
        answer["day_to_day_spending"] = from_to(
            b["benefits_prior"] + b["other_spending_prior"], spending,
            what="The general fund's current expense: salaries, benefits, supplies and services. Not building projects or debt.",
        )
    if b.get("benefits_prior") is not None and b.get("benefits_budget") is not None:
        extra = {}
        if spending:
            extra["share_of_day_to_day_spending"] = f"{b['benefits_budget'] / spending * 100:.1f}%"
        if b.get("prior_basis") == "original":
            extra["note"] = f"The {prior} figure is the original budget; no revised one was filed."
        answer["employee_benefits"] = from_to(b["benefits_prior"], b["benefits_budget"], median_key="benefits_change_pct", **extra)
    if b.get("other_spending_prior") is not None and b.get("other_spending_budget") is not None:
        answer["everything_else"] = from_to(
            b["other_spending_prior"], b["other_spending_budget"], median_key="other_spending_change_pct",
            what="Day-to-day spending other than employee benefits: salaries, supplies and services.",
        )
    if b.get("levy_change_pct") is not None:
        levy_change = _pct(b["levy_change_pct"])
        if b.get("levy_prior") is not None and b.get("levy_budget") is not None:
            answer["local_school_tax_levy"] = from_to(b["levy_prior"], b["levy_budget"], median_key="levy_change_pct", change=levy_change)
        else:
            answer["local_school_tax_levy"] = {"change": levy_change, **({"medians_of_the_change": m} if (m := medians("levy_change_pct", _pct)) else {})}
    if state_aid := b.get("state_aid"):
        k12 = state_aid["k12"]
        aid_extra: dict[str, Any] = {"by_category": {AID_CATEGORIES.get(c["key"], c["key"]): {prior: _money(c["start"]), year: _money(c["end"])} for c in state_aid["categories"]}}
        if (limit := state_aid.get("limit_pct")) is not None:
            aid_extra["limit"] = (
                f"Equalization, special education, transportation and security aid together can {'fall' if limit < 0 else 'rise'} "
                f"by no more than {abs(limit):g}% a year, and this district is at that limit: the formula alone would have "
                f"{'cut them further' if limit < 0 else 'given more'}."
            )
        answer["state_school_aid_k12"] = from_to(k12["start"]["value"], k12["end"]["value"], median_key="state_aid_change_pct", **aid_extra)
        if pre := state_aid.get("preschool"):
            answer["state_preschool_aid"] = from_to(
                pre["start"]["value"], pre["end"]["value"], what="Paid into a separate fund that can only be spent on preschool."
            )
    elif (aid := b.get("formula_aid_change")) is not None:
        answer["state_school_aid"] = (
            f"Up {_money(aid)} from last year" if aid > 0 else f"Down {_money(-aid)} from last year" if aid < 0 else "No change from last year"
        )
    if idea := b.get("idea_grant"):
        extra = {"what": "Federal money for students with disabilities, ages 3 to 21."}
        if idea.get("preliminary"):
            extra["note"] = f"The {idea['end']['year']} award is the state's preliminary figure."
        if idea.get("private_school_share"):
            extra["set_aside_for_students_placed_in_private_schools_by_their_parents"] = _money(idea["private_school_share"])
        answer["federal_special_education_grant_idea"] = from_to(
            idea["start"]["value"], idea["end"]["value"], idea["start"]["year"], idea["end"]["year"], median_key="idea_change_pct", **extra
        )
    if b.get("fund_balance_prior") is not None and b.get("fund_balance_budget") is not None:
        answer["surplus_budgeted_to_balance_the_budget"] = {
            prior: _money(b["fund_balance_prior"]),
            year: _money(b["fund_balance_budget"]),
            "what": "Planned amount, not what is left in reserve. Does not include capital or maintenance reserve withdrawals.",
        }
    if health := b.get("health_costs"):
        answer["health_insurance_costs_audited"] = from_to(
            health["start"]["value"], health["end"]["value"], health["start"]["year"], health["end"]["year"],
            median_key="health_change_pct",
            what="What the district actually spent, from its audited annual financial reports.",
        )
    staffing = b.get("staffing") or {}
    if spt := staffing.get("students_per_teacher"):
        answer["students_per_teacher"] = {
            **from_to(spt["start"]["value"], spt["end"]["value"], spt["start"]["year"], spt["end"]["year"], fmt=_ratio),
            **({"medians": m} if (m := medians("students_per_teacher", _ratio)) else {}),
        }
    if salary := staffing.get("median_teacher_salary"):
        answer["median_teacher_salary"] = {
            salary["year"]: _money(salary["value"]),
            **({"medians": m} if (m := medians("median_teacher_salary", _money)) else {}),
        }
    if b.get("statements"):
        answer["district_says"] = b["statements"]
    if b.get("comparable") is False:
        answer["medians_note"] = (
            "This district isn't counted in the county and state medians: its budget isn't comparable with a typical "
            "district's (a services commission, a very small benefits line, or state aid outside the school funding "
            "formula). Don't compare it with other districts."
        )
    elif b.get("comparable"):
        answer["medians_note"] = (
            "Medians are across districts whose budgets are comparable; services commissions and districts outside "
            "the state aid formula are left out."
        )
    if b.get("schools"):
        answer["schools_on_schoolz"] = [s["name"] for s in b["schools"]]
    sources = {
        "state_budget_report": b.get("budget_report_url"),
        "state_aid_file": b.get("aid_source_url"),
        "state_aid_files": [y["url"] for c in (state_aid["k12"], state_aid.get("preschool")) if c for y in (c["start"], c["end"]) if y.get("url")] if state_aid else None,
        "idea_award_files": [y["url"] for y in (idea["start"], idea["end"]) if y.get("url")] if idea else None,
        "audited_reports": [y["url"] for y in (health["start"], health["end"]) if y.get("url")] if health else None,
        "school_performance_reports": staffing.get("url"),
    }
    answer["sources"] = {k: v for k, v in sources.items() if v}
    return answer


def build_mcp_server(app: FastAPI) -> FastMCP:
    """Construct the FastMCP server bound to this app's own routes.

    Takes the FastAPI `app` instance as a parameter (rather than importing
    it) so main.py can build this after `app` exists and mount the result
    back onto that same `app` - avoiding a circular import between the two
    modules.
    """
    # streamable_http_path="/" so the canonical mounted URL is exactly
    # "/mcp" (see main.py's app.mount("/mcp", ...)) rather than "/mcp/mcp".
    # A bare POST to "/mcp" (no trailing slash) still gets a 307 to
    # "/mcp/" - that's Starlette's Mount always requiring a trailing slash
    # to match at all, at every nesting level, not something fixable by
    # how this is mounted. What *was* a real bug: in prod, behind Fly's
    # TLS-terminating edge, that redirect's Location header came back as
    # http:// instead of https://, which made curl (correctly) refuse to
    # resend the POST body across the downgrade. Fixed at the actual
    # source - uvicorn needs --proxy-headers to trust Fly's
    # X-Forwarded-Proto - see backend/fly.toml.
    #
    # transport_security: mcp >= 1.2x checks the Host header against a
    # localhost-only list whenever FastMCP's (unused here) host is left at
    # 127.0.0.1, so every prod request got "421 Invalid Host header". The
    # list is now the API's real names; MCP_ALLOWED_HOSTS adds more (a new
    # custom domain) without a code change.
    mcp = FastMCP(
        "schoolz-public",
        stateless_http=True,
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=_MCP_ALLOWED_HOSTS,
            allowed_origins=_MCP_ALLOWED_ORIGINS,
        ),
    )

    # In-process only - no real socket, no DNS, no dependency on this
    # app's own public hostname being reachable from itself. Every tool
    # below is a normal request against this same app's route handlers.
    app_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://schoolz-internal")
    # A *real* network client, used only to validate a third-party URL a
    # caller wants to submit in submit_community_content - that's an
    # external page, not one of this app's own routes.
    # Redirects are followed by check_public_page, re-checking each hop.
    web_client = httpx.AsyncClient(timeout=15.0, follow_redirects=False)

    async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
        """GET one of this app's own public routes and return the parsed JSON body.

        No auth header of any kind - every path this is called with is a
        route that requires none. A non-2xx response is surfaced as the
        raw response text rather than swallowed, since a school ID typo
        should read as an explicit error to the MCP client, not a silent
        empty result.
        """
        params = {k: v for k, v in (params or {}).items() if v is not None}
        response = await app_client.get(path, params=params)
        if response.status_code == 404 and (m := _SCHOOL_PATH_RE.match(path)):
            # Models guess slugs from names ("bret-harte-elementary" for
            # "bret-harte"). One school fits the guess: answer for it in this
            # same call - a retry would be a second tool round, re-sending the
            # whole conversation to the model. Several fit: say so, and the
            # model asks the visitor which one.
            matches = await _school_matches(m.group(1))
            if len(matches) == 1:
                response = await app_client.get(f"/schools/{matches[0]['slug']}{path[m.end():]}", params=params)
            else:
                return _unknown_school(m.group(1), matches)
        if response.status_code >= 400:
            return {"error": f"{response.status_code} {response.reason_phrase}", "detail": response.text}
        return response.json()

    async def _school_matches(ref: str) -> list[dict]:
        """Schools whose name or slug holds every distinctive word of `ref`."""
        response = await app_client.get("/schools")
        schools = response.json() if response.status_code == 200 else []
        wanted = _name_words(ref)
        return [s for s in schools if wanted and wanted <= _name_words(f"{s.get('name', '')} {s.get('slug', '')}")]

    def _unknown_school(ref: str, matches: list[dict]) -> dict:
        """What a tool returns for a school id/slug that fits no school, or several."""
        return {
            "error": f"No school has the id or slug '{ref}'.",
            "did_you_mean": [
                {"slug": s["slug"], "name": s["name"], "town": _town(s.get("address"))} for s in matches[:8]
            ],
            "hint": (
                "Several schools fit: ask the visitor which one they mean, by name and town, before looking "
                "anything up. None fit: call list_schools with `town`."
                if matches else "No school fits: call list_schools with `town` to find its slug."
            ),
        }

    async def _check_url_is_live(url: str) -> str | None:
        """Reject anything that isn't a real, reachable http(s) page before
        it reaches the review queue - a garbage/typo'd link wastes an
        admin's time looking at it, and this tool is meant to be usable by
        any MCP client, not just careful humans. Returns an error message,
        or None if the URL checks out.

        No domain allowlist here on purpose - the whole point of this tool
        is covering sources beyond Smore (handbooks, fliers, lunch-menu
        PDFs live on all kinds of domains), so "is this real" is the bar,
        not "is this from a known host."
        """
        return await check_public_page(web_client, url)

    async def _resolve_school(school_id_or_slug: str) -> dict | None:
        """Fetch a school's own record, for its display name / real id / type.

        Returns None on a lookup failure (already-surfaced 404/etc from
        `_get`) so callers can short-circuit instead of building a gap
        note around a school that doesn't exist.
        """
        school = await _get(f"/schools/{school_id_or_slug}")
        return school if isinstance(school, dict) and "error" not in school else None

    # -----------------------------------------------------------------
    # Schools
    # -----------------------------------------------------------------

    @mcp.tool()
    async def list_schools(town: str | None = None) -> Any:
        """List tracked schools as a directory (public, no auth needed).

        Returns each school's id, slug, name, short_name, school_type
        (elementary/middle/high/alternative/other), address and district_id.
        `town` (e.g. "Haddonfield") keeps only schools whose name or address
        mentions it - pass it whenever the question names a place. For one
        school's phone, website, hours or bell schedule, call get_school or
        get_school_today. Use a school's `slug` (preferred, stable) or `id`
        as the `school_id_or_slug` argument to every other school tool.
        """
        data = await _get("/schools")
        if not isinstance(data, list):
            return data
        # Full records for every tracked school ran past 200k tokens (bell
        # periods alone were a fifth of it): prod's chatbot 500'd on "which
        # schools are in X?", and a Sonnet escalation cached the lot.
        rows = [{k: s.get(k) for k in _SCHOOL_DIRECTORY_FIELDS} for s in data]
        if town and town.strip():
            needle = town.strip().lower()
            rows = [r for r in rows if needle in (r["name"] or "").lower() or needle in (r["address"] or "").lower()]
        return _finalize(rows)

    @mcp.tool()
    async def get_school(school_id_or_slug: str) -> Any:
        """Get one school's full record by id or slug (e.g. "bret-harte-elementary")."""
        return await _get(f"/schools/{school_id_or_slug}")

    @mcp.tool()
    async def get_school_today(school_id_or_slug: str) -> Any:
        """The same "Today" snapshot schoolz's home page shows for one school.

        Includes today's day status (open/closed/early_dismissal/delayed),
        bell hours, elementary/high-school rotation day, today's + tomorrow's
        lunch, SACC essentials, role-based contacts, the next 5 dated items,
        any closure/early-dismissal alert within 7 days, and a Mon-Fri week
        strip. The single richest call for "what does a parent need to know
        about this school right now." It only looks about a week ahead: for
        "when is the next half day / day off", also search
        list_calendar_items with q ("half day", "no school"); for "is there
        school on <a date>", call get_school_day.
        """
        return await _get(f"/schools/{school_id_or_slug}/today")

    @mcp.tool()
    async def get_school_day(school_id_or_slug: str, date: str) -> Any:
        """Is there school at one school on one date, any distance ahead or
        back - the one call for "is there school on Election Day", "closed
        for Veterans Day?", "is Friday a half day?". `date` is YYYY-MM-DD:
        work out a named day's date yourself first.

        Returns `school_day` (regular school day / no school / early
        dismissal / delayed opening / weekend), the `reason` when it isn't a
        regular day, the rotation day, and that day's other calendar items.
        Uses the same rules as the Today view: only an item that says closed
        or no school closes it, so an event like "Board of Education
        Election Day" leaves it a regular school day.
        """
        try:
            day = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            return {"error": f"date must be YYYY-MM-DD, got '{date}'"}
        school = await _get(f"/schools/{school_id_or_slug}")
        if not isinstance(school, dict) or "error" in school:
            return school
        found = await _get("/calendar", {
            "school_id": school["slug"],
            "start": (day - timedelta(days=1)).isoformat(),
            "end": (day + timedelta(days=1)).isoformat(),
        })
        if not isinstance(found, list):
            return found
        titles = [str(i.get("title") or "") for i in found if day in _days_covered(i)]
        rotation = next((t for t in titles if _ROTATION_TITLE_RE.match(t)), None)
        events = [t for t in titles if not _ROTATION_TITLE_RE.match(t)]
        # "K-8 Single Session" is a half day for the K-8 schools only.
        status, label = classify_day([t for t in events if not other_grades_only(t, school.get("school_type"))])
        if status == "open":
            school_day = "weekend" if day.weekday() >= 5 else "regular school day"
            if school_day == "regular school day" and day.month in (7, 8) and not rotation:
                school_day = "summer - no school unless a summer program is listed"
        else:
            school_day = _DAY_EFFECTS[status]
        return {
            "school": f"{school['name']}" + (f" in {where}" if (where := _town(school.get("address"))) else ""),
            "date": day.isoformat(),
            "weekday": day.strftime("%A"),
            "school_day": school_day,
            "reason": label if status != "open" else None,
            "rotation_day": rotation,
            "other_items": [t for t in events if classify_day([t])[0] == "open"],
        }

    @mcp.tool()
    async def list_school_staff(school_id_or_slug: str) -> Any:
        """List a school's staff directory (name, title, email, role classification).

        `role` is a deterministic classification (principal / assistant_principal
        / nurse / counselor / secretary / sacc / social_worker / psychologist /
        null) derived from each person's title, not a raw scrape field.

        If nothing's found, the result includes a `note` with concrete next
        steps (ask the school to publish a directory, or submit a link) rather
        than just an empty list - see submit_community_content.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(f"/schools/{school_id_or_slug}/staff")
        if isinstance(data, list):
            # Role holders (principal, nurse, counselor...) first, everyone else
            # after, each by name: they're who people ask about, and the chat
            # keeps only the start of a long result (chatbot.fit_tool_result).
            data = sorted(data, key=lambda s: not s.get("role"))
        if not school:
            return _finalize(data)
        return _finalize(_with_gap_note(data, "a staff directory", school["short_name"] or school["name"]))

    @mcp.tool()
    async def list_school_documents(school_id_or_slug: str, include_superseded: bool = False) -> Any:
        """List a school's discovered reference documents (handbook, bell schedule, etc.).

        Each has a `doc_type`, an `academic_year` when one could be parsed, and
        `is_current` - by default only current-year documents are returned;
        pass include_superseded=True to see older versions too.

        If nothing's found, the result includes a `note` with concrete next
        steps (ask the school for a handbook link, or submit one) rather than
        just an empty list - see submit_community_content.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(f"/schools/{school_id_or_slug}/documents", {"include_superseded": include_superseded})
        if not school:
            return _finalize(data)
        return _finalize(_with_gap_note(data, "a handbook or other reference document", school["short_name"] or school["name"]))

    @mcp.tool()
    async def get_school_transportation(school_id_or_slug: str) -> Any:
        """Bus/transportation info for one school: office contacts, late-bus
        contractor and route numbers (late_bus is null where the district
        lists no contractor for this school; late_bus_policy then holds the
        district's own words, if any), bus-stop-change procedure, lost-items
        policy. daily_buses_note, when set, is the district saying who runs
        its daily buses: a county vocational school's students ride their
        home district's buses, so send the visitor to that district's
        transportation office. Rolled up from the school's district, since
        almost none of this is genuinely per-school.

        If null, the result includes a `note` pointing at the district's
        transportation office instead of a submission form - this data is
        admin-configured per district, not community-submittable.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(f"/schools/{school_id_or_slug}/transportation")
        if not school:
            return data
        return _with_gap_note(data, "transportation information", school["short_name"] or school["name"], submittable=False)

    @mcp.tool()
    async def get_school_sacc(school_id_or_slug: str) -> Any:
        """Before/after-school child care (SACC) info for one school, or null
        if the school doesn't host a SACC program.

        A null result for a middle/high school is expected (SACC is K-5 only)
        and returned as plain null with no note. A null result for an
        elementary school could genuinely mean no SACC program, or could mean
        it just isn't tracked yet - the result includes a `note` in that case
        since it's worth double-checking rather than assuming.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(f"/schools/{school_id_or_slug}/sacc")
        if not school or school.get("school_type") != "elementary":
            return data
        return _with_gap_note(data, "SACC (before/after-school care) information", school["short_name"] or school["name"])

    @mcp.tool()
    async def get_school_lunch_menu(school_id_or_slug: str, meal_type: str = "lunch") -> Any:
        """This school's lunch (or meal_type="breakfast") menu, with day-by-day
        items when available. Resolves the school's own newsletter-embedded
        menu first, falling back to the shared district+school_type PDF-based
        menu - the caller never needs to know which source it came from.

        If null, the result includes a `note` with concrete next steps (ask
        the school to publish a menu, or submit one) rather than just null -
        this is a real, documented gap for several preschools today.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(f"/schools/{school_id_or_slug}/lunch-menu", {"meal_type": meal_type})
        if not school:
            return data
        return _with_gap_note(data, f"a {meal_type} menu", school["short_name"] or school["name"])

    @mcp.tool()
    async def list_school_newsletters(school_id_or_slug: str) -> Any:
        """List the Smore newsletters tracked for one school (id, url, label, last_scanned_at).

        If none are tracked, the result includes a `note` - this is the single
        biggest lever on how much of schoolz's content exists for a school, so
        an empty list here is worth actively surfacing to a parent, not just
        reporting.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(f"/schools/{school_id_or_slug}/newsletters")
        if not school:
            return _finalize(data)
        return _finalize(_with_gap_note(data, "a tracked Smore newsletter (or equivalent)", school["short_name"] or school["name"]))

    @mcp.tool()
    async def list_school_content(
        school_id_or_slug: str,
        category: str | None = None,
        q: str | None = None,
        include_superseded: bool = False,
    ) -> Any:
        """List extracted content items for one school - events, deadlines,
        reminders, policies, PTA info, staff mentions, etc. - drawn from its
        own newsletters plus its district's district-wide items (e.g. holiday
        closures), so a caller never has to separately query the district.

        `category` filters to one of: event, deadline, initiative, reminder,
        policy_change, procedure, program, busing, funding, volunteer,
        org_club, merch_ad, pta, person, lunch_menu, marking_period.
        `q` does a text search across title/description.

        An empty result with no category/q filter includes a `note` - it
        usually means this school has no newsletter feeding schoolz yet. An
        empty result from a narrow category/q filter is just "nothing matched
        that filter" and gets no note, since that's the expected, correct
        answer most of the time.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(
            f"/schools/{school_id_or_slug}/content",
            {"category": category, "q": q, "include_superseded": include_superseded},
        )
        if not school or category or q:
            return _finalize(data)
        return _finalize(_with_gap_note(data, "any tracked events, deadlines, or other content", school["short_name"] or school["name"]))

    # -----------------------------------------------------------------
    # High-school class years
    # -----------------------------------------------------------------

    @mcp.tool()
    async def list_school_class_years(school_id_or_slug: str) -> Any:
        """List a high school's per-graduating-class pages (grad year, label,
        grade-level principals/advisors, Instagram/source links).

        Only high schools have class-year pages - every other school_type
        always returns an empty list, which is expected and carries no gap
        note (there's nothing to submit here). Use a grad_year from this
        list with get_school_class_year to get one class's actual content
        and payment schedule.
        """
        school = await _resolve_school(school_id_or_slug)
        data = await _get(f"/schools/{school_id_or_slug}/class-years")
        if not school or school.get("school_type") != "high":
            return _finalize(data)
        return _finalize(_with_gap_note(data, "any graduating-class pages", school["short_name"] or school["name"]))

    @mcp.tool()
    async def get_school_class_year(school_id_or_slug: str, grad_year: int) -> Any:
        """One graduating class's page: its own record (label, grade-level
        principals/advisors, Instagram/source links), its tracked content
        (fundraisers, trip announcements, deadlines - the same extraction
        list_school_content draws on, scoped to this class), and its
        payment schedule (trip/dues amounts, payment windows, refund
        deadlines - the same numbers a parent sees on the website; every
        field is public except the per-account "have I paid this" checkbox,
        which only exists for a real signed-in guardian and always comes
        back null here).

        grad_year: the class's graduating year, e.g. 2027 - as it appears
            in the site's /schools/{slug}/class-of-2027 URL.

        A class-year page is created lazily the first time anyone looks it
        up, so this never 404s for a real high school - an unpopulated year
        just comes back with empty content/payments and a note pointing at
        submit_community_content (e.g. a link to the class's payschools
        page or fundraiser announcement).
        """
        school = await _resolve_school(school_id_or_slug)
        class_year = await _get(f"/schools/{school_id_or_slug}/class-years/{grad_year}")
        content = await _get(f"/schools/{school_id_or_slug}/class-years/{grad_year}/content")
        payments = await _get(f"/schools/{school_id_or_slug}/class-years/{grad_year}/payments")
        if not school:
            return {"class_year": class_year, "content": _finalize(content), "payments": _finalize(payments)}
        name = f"the Class of {grad_year} at {school['short_name'] or school['name']}"
        return {
            "class_year": class_year,
            "content": _finalize(_with_gap_note(content, "any tracked fundraisers, deadlines, or other content", name)),
            "payments": _finalize(_with_gap_note(payments, "a payment schedule", name)),
        }

    # -----------------------------------------------------------------
    # Districts
    # -----------------------------------------------------------------

    @mcp.tool()
    async def list_districts() -> Any:
        """List every tracked school district (id, name, config)."""
        return _finalize(await _get("/districts"))

    @mcp.tool()
    async def get_district_transportation(district_id: str) -> Any:
        """District-wide transportation info: office hours/staff, the
        late-bus contractor list, delay-notification policy, bus-stop-change
        and lost-items procedures. This is the same data
        get_school_transportation resolves down to one school - call this
        directly when you already have a district_id rather than a school.

        If null, the result includes a `note` pointing at the district's own
        transportation office rather than a submission form - this is
        admin-configured per district, not something a parent submits.
        """
        districts = await _get("/districts")
        name = district_id
        if isinstance(districts, list):
            match = next((d for d in districts if d.get("id") == district_id), None)
            if match:
                name = match.get("name", district_id)
        data = await _get(f"/districts/{district_id}/transportation")
        return _with_gap_note(data, "transportation information", name, submittable=False)

    # -----------------------------------------------------------------
    # District budgets (every New Jersey district, not only tracked ones)
    # -----------------------------------------------------------------

    @mcp.tool()
    async def get_district_budget(district: str, county: str | None = None) -> Any:
        """A New Jersey school district's budget for this school year against
        last year: day-to-day spending, employee benefits, the local school
        tax levy, state aid, surplus used to balance the budget, audited
        health insurance costs, students per teacher and median teacher
        salary, with the county and New Jersey medians and the district's
        own words where there are any. Covers every district in New Jersey,
        not only the ones schoolz tracks. Budgets are set district-wide, so
        every school in a district shares these figures.

        `district`: the district's name or its town ("Cherry Hill"), or a
        school's name or slug (answers for that school's district). Pass
        `county` when the visitor names one, or to pick between districts
        the lookup says fit. Give the figures with their years and link the
        district's page; never rank districts or call a budget high, low,
        good or bad.
        """
        ref = district.strip()
        index = await _get("/budgets")
        if not isinstance(index, dict) or "error" in index:
            return index
        districts = index.get("districts") or []
        if county and county.strip():
            wanted = county.strip().lower().removesuffix(" county").strip()
            districts = [d for d in districts if (d.get("county") or "").lower() == wanted]
        slug = next((d["slug"] for d in districts if d["slug"] == ref.lower()), None)
        matches = [] if slug else _match_districts(ref, districts)
        if not slug and not matches and ref:
            # Not a district's name: a school's, answered for its district.
            school_budget = await _get(f"/schools/{re.sub(r'[^a-z0-9]+', '-', ref.lower()).strip('-')}/budget")
            if school_budget is None:
                return {
                    "error": f"'{ref}' isn't one of a New Jersey district's own elementary, middle or high schools "
                             "(a preschool, or a private school), so no district budget is listed for it.",
                    "hint": "If the visitor means the public school district in its town, call again with the town's name.",
                }
            if candidates := school_budget.get("did_you_mean"):
                # Several schools fit; when they're all one district's, that's the answer.
                found = {((await _get(f"/schools/{c['slug']}/budget")) or {}).get("slug") for c in candidates}
                if len(found) != 1 or None in found:
                    return school_budget
                slug = found.pop()
            elif school_budget.get("slug"):
                slug = school_budget["slug"]
            else:
                # A school schoolz doesn't track: its town's district, if only one fits.
                fits = _match_districts(" ".join(_district_words(ref) - _SCHOOL_TYPE_WORDS), districts)
                matches = fits if len(fits) == 1 else []
        others: list[dict] = []
        if not slug and len(matches) > 1 and len(tracked := [d for d in matches if d.get("tracked")]) == 1:
            # schoolz's visitors are its own districts' families: answer for the
            # one it covers, and say which others share the name.
            others = [d for d in matches if d is not tracked[0]]
            matches = tracked
        if not slug and len(matches) == 1:
            slug = matches[0]["slug"]
        if not slug:
            if not matches:
                return {
                    "error": f"No New Jersey school district or tracked school fits '{ref}'.",
                    "hint": "Ask the visitor for the district's name or its town (and county, if they know it), then call again.",
                }
            return {
                "error": f"{len(matches)} New Jersey districts fit '{ref}'.",
                "did_you_mean": [{"slug": d["slug"], "name": d["name"], "county": d.get("county")} for d in matches[:10]],
                "hint": "Ask the visitor which one they mean, by name and county, then call again with its slug."
                if len(matches) <= 10 else "Too many fit: ask the visitor for the town and county, then call again.",
            }
        budget = await _get(f"/budgets/{slug}")
        if not isinstance(budget, dict) or "error" in budget:
            return budget
        web = os.getenv("PUBLIC_WEB_URL", "http://localhost:5173").rstrip("/")
        answer = _budget_answer(budget, f"{web}/budgets/{slug}")
        if others:
            answer["other_districts_with_this_name"] = {
                "districts": [f"{d['name']} ({d.get('county')} County)" for d in others[:10]],
                "hint": "Answered for the district schoolz covers. End the answer with one line naming these, in case the visitor meant one.",
            }
        return answer

    # -----------------------------------------------------------------
    # Calendar
    # -----------------------------------------------------------------

    @mcp.tool()
    async def list_calendar_items(
        start: str | None = None,
        end: str | None = None,
        school_id: str | None = None,
        school_ids: str | None = None,
        category: str | None = None,
        q: str | None = None,
        include_rotation_days: bool = False,
    ) -> Any:
        """Search dated calendar items (events/deadlines/initiatives/marking
        periods) across schools and districts. Entirely public data. With no
        school_id or school_ids (and no q) it covers every school but one
        week at most, from today unless start/end say otherwise; name a
        school for a longer range. With a school, the default is 30 days ago
        to about a year ahead (a range may span at most 400 days).
        "The district calendar" in a question means all of this - district
        and school items together - not just district-wide ones.

        start/end: ISO-8601 datetimes bounding the search window (both optional).
        school_id: narrow to one school (id or slug).
        school_ids: comma-separated ids/slugs to narrow to several schools at once.
        category: one of event, deadline, initiative, marking_period.
        q: free-text search across title/description, unbounded by date ahead
           and up to 400 days back -
           useful for finding something like "graduation" regardless of when
           start/end would otherwise cut the search off.
        Each item's day_effect says whether it changes the school day (no
        school / early dismissal / delayed opening / none) - an event named
        after a holiday or an election is not a closing unless it says so.
        include_rotation_days: the "Day 1".."Day 6" (or "Day A".."Day F") rotation markers (which
           letter-day it is) are left out by default - there's one on nearly
           every school day, and listed as events they buried the real ones.
           Set true only when asked which rotation day a date is.
        """
        if school_id:
            # /calendar returns [] for a school it doesn't know, which read as
            # "nothing scheduled": the chatbot guessed "bret-harte-elementary"
            # (the slug is "bret-harte") and told a parent there was no half
            # day. Resolve it first, with _get's guessed-slug matching.
            school = await _get(f"/schools/{school_id}")
            if not isinstance(school, dict) or "error" in school:
                return school
            school_id = school["slug"]
        params = {"start": start, "end": end, "school_id": school_id, "school_ids": school_ids, "category": category}
        terms = [q]
        if q and any(t in q.lower() for t in _HALF_DAY_TERMS):
            # Asked for "half day", Cherry Hill's calendar says "EARLY DISMISSAL".
            terms = list(_HALF_DAY_TERMS)
        data: Any = []
        seen: set[Any] = set()
        for term in terms:
            found = await _get("/calendar", {**params, "q": term})
            if not isinstance(found, list):
                return found
            for item in found:
                if item.get("id") not in seen:
                    seen.add(item.get("id"))
                    data.append(item)
        if len(terms) > 1:
            data.sort(key=lambda i: str(i.get("start_date") or ""))
        if not include_rotation_days:
            data = [i for i in data if not _ROTATION_TITLE_RE.match(str(i.get("title", "")))]
        data = _with_day_effect(data)
        if len(data) > _MAX_CALENDAR_ITEMS:
            # An unfiltered search ("early dismissal" across every school)
            # came back as 750k tokens and the model call failed. Keep what's
            # coming up, and say how to narrow it.
            today = datetime.now(UTC).date().isoformat()
            upcoming = [i for i in data if str(i.get("start_date") or "") >= today]
            kept = (upcoming or data)[:_MAX_CALENDAR_ITEMS]
            return {
                "count": len(data),
                "items": kept,
                "note": f"Too many to list: showing {len(kept)} of {len(data)}"
                + (", upcoming only" if upcoming else "")
                + ". Narrow with school_id, school_ids or start/end.",
            }
        return _finalize(data)

    # -----------------------------------------------------------------
    # Smore newsletters
    # -----------------------------------------------------------------

    @mcp.tool()
    async def list_newsletters() -> Any:
        """List every tracked Smore newsletter across all schools/districts
        (id, url, label, school_slug or district_id, last_scanned_at)."""
        return _finalize(await _get("/smore-newsletters"))

    @mcp.tool()
    async def list_newsletter_blocks(newsletter_id: str) -> Any:
        """List the raw parsed content blocks (text/image/link) for one
        tracked Smore newsletter, in publication order. This is the
        unextracted source material - for the structured events/deadlines/etc.
        already pulled from it, use list_school_content instead.

        An empty result here means the newsletter is tracked but hasn't been
        scanned yet (or its scan hasn't found blocks) - a scheduling/timing
        thing, not a missing-source thing, so the note (if any) points at
        waiting for the next scan rather than at submitting anything.
        """
        data = await _get(f"/smore-newsletters/{newsletter_id}/blocks")
        if isinstance(data, dict) and "error" in data:
            return data
        if _is_empty(data):
            return {
                "result": data,
                "note": (
                    "This newsletter is already tracked by schoolz but hasn't produced any parsed content yet - it may "
                    "not have been scanned yet, or the scan found nothing new. This isn't something to submit a link "
                    "for; if it persists, it's worth flagging to a schoolz admin as a possibly broken or outdated "
                    "newsletter URL."
                ),
            }
        return _finalize(data)

    # -----------------------------------------------------------------
    # Seasonal guides
    # -----------------------------------------------------------------

    @mcp.tool()
    async def get_seasonal_guides(season: str | None = None) -> Any:
        """Seasonal guides running right now - e.g. a Halloween house map, a
        fall-festival or turkey-trot roundup, a Christmas lights map
        (season: "halloween", "fall" for November and Thanksgiving,
        "winter" for Christmas; or omit for every active season). Use for
        "where can we see Halloween houses / decorations / lights", "what
        fall things are there to do" or "where are the Christmas lights".

        These are links to guides other people publish (title, publisher,
        url, a one-line note) - schoolz doesn't hold their listings, so
        never name specific houses or invent stops: point the person to the
        guide as a [title](url) link and credit its publisher. An empty
        result means no guide is active for that season right now.
        """
        query = f"?season={season}" if season else ""
        return _finalize(await _get(f"/seasonal-guides{query}"))

    @mcp.tool()
    async def find_seasonal_attractions(
        season: str | None = None,
        kind: str | None = None,
        scare_level: str | None = None,
        on_date: str | None = None,
        open_only: bool = False,
    ) -> Any:
        """Places open for a season - haunted hayrides and trails, flashlight
        corn mazes, drive-through light shows, Santa visits - that ordinary
        event listings miss, plus the season's big one-day events: turkey
        trots, the Thanksgiving parade, town tree lightings and Christmas
        parades, and places to volunteer as a family over the holidays. Use
        for "any haunted hayrides near Voorhees", "something not too scary
        for a 7-year-old", "what's open Friday night", "is there a turkey trot
        with a kids' run", "where can we see Santa", "where can we volunteer
        with the kids on Thanksgiving".

        season: "halloween", "fall" (November: Thanksgiving) or "winter"
            (Christmas); omit for any.
        kind: haunt, hayride, corn_maze, trail, turkey_trot, race, parade,
            farm, light_show, santa, train, market, tree_lighting, ice_rink,
            festival or volunteer. A volunteer result's ages is the youngest
            the organizer takes and ticket_url its sign-up; a place that takes
            volunteers all season is listed under both fall and winter, so
            name it once.
        scare_level: family (not scary), mild, or scary - the venue's own
            description; null in a result means unknown, so say so for kids.
            Halloween only: other seasons leave it null.
        on_date: YYYY-MM-DD, default today. Results are attractions still
            running then; open_on_day is true/false, or null when the venue
            only says "select nights" - then send people to its site rather
            than promising it's open. open_dates is its next few open nights.
        open_only: only those open (or possibly open) on on_date.

        Each result has a town and address but distance isn't computed here:
        judge "near X" from the towns. Give the schedule, price and ages as
        listed, and link the venue's url. Results come soonest first, as many
        as fit (`returned` of `matched`); when `more` is set there are others,
        so narrow the call rather than saying that's all.
        """
        params = {"season": season, "kind": kind, "scare_level": scare_level, "on": on_date, "open_only": open_only or None}
        rows = await _get("/seasonal-attractions", params)
        if not isinstance(rows, list):  # an error, passed on as it came
            return _finalize(rows)
        day = on_date or today_et().isoformat()
        items: list[dict] = []
        size = 0
        for row in rows:
            item = _compact_attraction(row, day)
            size += len(json.dumps(item, default=str)) + 2
            if size > _ATTRACTION_BUDGET_CHARS:
                break
            items.append(item)
        result: dict[str, Any] = {"matched": len(rows), "returned": len(items), "items": items}
        if len(items) < len(rows):
            result["more"] = (f"{len(rows) - len(items)} more not shown - narrow by kind, season or on_date "
                              "(with open_only for one night) to see them.")
        return result

    # -----------------------------------------------------------------
    # Localz community resources
    # -----------------------------------------------------------------

    async def _search_listings(body: dict) -> tuple[list[dict], int]:
        response = await app_client.post("/resources/search", json={**body, "page_size": _RESOURCE_POOL})
        response.raise_for_status()
        data = response.json()
        return data["items"], data["total"]

    @mcp.tool()
    async def search_resources(query: str | None = None, category: str | None = None, county: str | None = None) -> Any:
        """Community resources and programs in New Jersey from Localz, for
        people of every age: senior centers and services for older adults,
        food pantries, housing and bill help, health care, legal help, adult
        classes, child care. Use for "is there a senior center", "where can I
        get food", "who helps with rent". For dated things to go to, use
        find_local_events as well.

        query: one short term - "senior center", "food pantry", "ESL". What's
            typed is private: it's never logged.
        category: optional - food, english, housing-bills, health, kids-family,
            money-work, legal-safety or everyday-needs.
        county: a New Jersey county, listings serving it come first; Camden if
            omitted. Burlington and Gloucester are next door to Camden.

        Give each listing's name as a [name](url) link with its phone and
        hours. "Location shared after you call" means the address is private
        on purpose: say that, and never guess one.
        """
        wanted = (county or "Camden").strip().removesuffix(" County").removesuffix(" county")
        body: dict[str, Any] = {
            "county": next((c for c in NJ_COUNTIES if c.lower() == wanted.lower()), None),
            "category": category if category in CATEGORIES else None,
        }
        phrase = (query or "").strip().lower()[:100]
        words = [w for w in phrase.split() if len(w) >= 3 and w not in STOPWORDS]
        terms = [phrase] if phrase else []
        items, total = await _search_listings({**body, "query": phrase or None})
        if phrase and len(items) < _RESOURCE_RESULTS:
            # The route matches the whole phrase, and nothing is listed as
            # "senior activities": fall back to its words, keeping exact hits first.
            terms = list(dict.fromkeys(t for w in words for t in search_terms(w)))[:_RESOURCE_MAX_TERMS]
            seen = {r["id"] for r in items}
            for term in terms:
                # No category here: models guess it (a senior center under "kids-family").
                more, _ = await _search_listings({"county": body["county"], "query": term})
                fresh = [r for r in more if r["id"] not in seen]
                seen.update(r["id"] for r in fresh)
                items += fresh
            total = len(items)
        ranked = sorted(items, key=lambda r: _resource_fit(r, terms))[:_RESOURCE_RESULTS]
        result: dict[str, Any] = {"matched": total, "returned": len(ranked), "items": [_resource_item(r) for r in ranked]}
        if total > len(ranked):
            result["more"] = page_url("/localz")
        return result

    # -----------------------------------------------------------------
    # How to use schoolz itself
    # -----------------------------------------------------------------

    @mcp.tool()
    async def get_app_help(topic: str | None = None) -> Any:
        """How to use the schoolz website/app itself - use this for any
        "how do I...", "where is...", or "what does ... do" question about
        schoolz (not about a school). Returns the written guide for one
        topic; call with no topic to get the list of topics.

        topic: one of getting_started, today, schools, absence, calendar,
            lunch, directory, budgets, local, account, children, invites,
            kids_schoolwork, student_help, notifications, language,
            missing_info, privacy.
        """
        return app_help(topic)

    # -----------------------------------------------------------------
    # Community submissions (the "add it yourself" half of the advocacy loop)
    # -----------------------------------------------------------------

    @mcp.tool()
    async def submit_community_content(
        url: str,
        description: str,
        school_id_or_slug: str | None = None,
        district_id: str | None = None,
        submitter_name: str | None = None,
        submitter_email: str | None = None,
    ) -> Any:
        """Submit a link (a Smore newsletter, a handbook, a flier, any page
        with real school/district information) for a schoolz admin to review
        and add. This is the concrete action behind every gap `note` returned
        by the other tools - use it when a user already has a link that would
        close a gap, rather than only telling them to submit it themselves.

        No login is required - this hits schoolz's public, no-auth submission
        endpoint - but nothing submitted here goes live automatically. Every
        submission lands as "pending" until a human admin reviews it, so treat
        this as "hand it to schoolz for review," not "publish this now."

        url: the link to submit. Required - this tool doesn't support
            uploading a file; for a printed flier with no online copy, direct
            the user to https://schoolz.sitenaut.com/contact instead. Checked
            for being a real, live http(s) page before submission - a
            dead/typo'd link is rejected with an error rather than queued.
        description: what this is and what gap it fills (e.g. "Bret Harte's
            current parent handbook" or "Chesterbrook's lunch menu for
            October"). Required - an admin reviewing a bare URL with no
            context is far less likely to act on it quickly.
        school_id_or_slug: the school this is about, if it's school-specific
            (id or slug, e.g. "bret-harte-elementary"). Resolved to the
            school's real id automatically. Omit for district-wide content.
        district_id: the district this is about, if it's district-wide rather
            than school-specific (e.g. a district calendar feed). Omit if
            school_id_or_slug is set - a submission is about one or the other,
            not both.
        submitter_name / submitter_email: optional, in case the admin wants to
            follow up. Never required, and never sent anywhere except to
            schoolz's own review queue.
        """
        url = url.strip()
        url_problem = await _check_url_is_live(url)
        if url_problem:
            return {"error": url_problem}

        resolved_school_id = None
        if school_id_or_slug:
            school = await _resolve_school(school_id_or_slug)
            if not school:
                return {"error": f"Unknown school: {school_id_or_slug}"}
            resolved_school_id = school["id"]

        form = {"url": url, "description": description[:2000]}
        if resolved_school_id:
            form["school_id"] = resolved_school_id
        if district_id:
            form["district_id"] = district_id
        if submitter_name:
            form["submitter_name"] = submitter_name[:200]
        if submitter_email:
            form["submitter_email"] = submitter_email[:255]

        # /submissions limits and records submissions per connection, and an
        # in-process request's only address is the transport's peer - by
        # default 127.0.0.1, one bucket shared by every MCP and chat user.
        # So the outer caller's address goes in as that peer.
        peer = (caller_ip_var.get() or "127.0.0.1", 0)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=peer), base_url="http://schoolz-internal"
        ) as submit_client:
            response = await submit_client.post("/submissions", data=form)
        if response.status_code >= 400:
            return {"error": f"{response.status_code} {response.reason_phrase}", "detail": response.text}

        result = response.json()
        result["note"] = (
            "Submitted for review - a schoolz admin looks at every submission before it becomes public, so this won't "
            "appear immediately. Thank the user for contributing; there's nothing further for them to do."
        )
        return result

    return mcp
