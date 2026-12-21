#!/usr/bin/env python3
"""Prints the prod visit report from page_visits (GET /page-views), and what
is counted about summer camps (GET /camps/reminder-counts).

    python3 .claude/skills/visits/report.py [days]     # default 10

Needs a prod API key with analytics.view in env/api-keys.env
(scripts/schoolz-api.sh login prod). Counts are visits per day (Eastern),
never people: page_visits is aggregate-only by design.
"""
import collections
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
TZ = ZoneInfo("America/New_York")
days = int(sys.argv[1]) if len(sys.argv) > 1 else 10



def api_get(path: str) -> tuple[str, str]:
    """The body and HTTP status of a prod GET ("?" when the call itself failed)."""
    out = subprocess.run(
        ["bash", str(ROOT / "scripts/schoolz-api.sh"), "prod", "GET", path], capture_output=True, text=True
    )
    body, _, status = out.stdout.rpartition("\nHTTP ")
    if out.returncode != 0:
        return body or out.stderr, "?"
    return body, status.strip()


body, status = api_get(f"/page-views?days={days}")
if status != "200":
    sys.exit(f"API call failed (HTTP {status}): {body.strip()[:300]}\n"
             "403 means the saved key lacks analytics.view - run: bash scripts/schoolz-api.sh login prod")
rows = json.loads(body)["rows"]

now = datetime.now(TZ)
today = now.strftime("%Y-%m-%d")
yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")

by_day = collections.defaultdict(collections.Counter)
by_path = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
for r in rows:
    by_day[r["day"]][r["source"]] += r["count"]
    by_path[r["day"]][r["path"]][r["source"]] += r["count"]


# "team" is a browser flagged as the team's own. Older rows say "internal",
# which only ever meant a session that started from one of our own pages
# (now "self") - real visitors, so it counts as outside.
TEAM = "team"
# "crawler" is a load the browser identified as a crawler or automated
# browser (frontend/src/lib/prerenderReady.ts). Before that label existed
# such loads were dropped, not counted, so days before its first row show
# "-" rather than a 0 that would read as "no crawlers".
CRAWLER = "crawler"
NOT_OUTSIDE = {TEAM, CRAWLER}
crawler_since = min((r["day"] for r in rows if r["source"] == CRAWLER), default=None)


def outside(c: collections.Counter) -> int:
    return sum(n for s, n in c.items() if s not in NOT_OUTSIDE)


def crawlers(day: str, c: collections.Counter) -> str:
    return str(c.get(CRAWLER, 0)) if crawler_since and day >= crawler_since else "-"


def group(path: str) -> int:
    """Sort order: site pages, then /budgets and each district's budget page, then school pages."""
    if path == "/budgets" or path.startswith("/budgets/"):
        return 1
    return 2 if path.startswith("/schools/") else 0


print(f"As of {now:%a %b %-d, %-I:%M %p} Eastern\n")
print("## Daily (outside = people: everything but 'team', the team's flagged browsers, and 'crawler')")
print(f"{'day':<16}{'outside':>8}{'team':>6}{'crawler':>9}  sources (outside)")
for day in sorted(by_day):
    c = by_day[day]
    label = datetime.strptime(day, "%Y-%m-%d").strftime("%a %b %-d")
    if day == today:
        label += " *"
    srcs = ", ".join(f"{s} {n}" for s, n in c.most_common() if s not in NOT_OUTSIDE)
    print(f"{label:<16}{outside(c):>8}{c.get(TEAM, 0):>6}{crawlers(day, c):>9}  {srcs}")
print("(* today, partial)")
if crawler_since:
    print(f"(crawler: counted from {crawler_since}; earlier days show - because they were dropped, not counted)\n")
else:
    print("(crawler: no crawler rows in this window - before the label shipped, crawlers were dropped, not counted)\n")

for day, name in ((yesterday, "Yesterday"), (today, "Today so far")):
    paths = by_path.get(day)
    if not paths:
        print(f"## {name}: no visits\n")
        continue
    print(f"## {name} by page (outside visits; budget pages, then school pages, at the bottom)")
    ordered = sorted(paths.items(), key=lambda kv: (group(kv[0]), -outside(kv[1])))
    for path, c in ordered:
        if outside(c) == 0:
            continue
        srcs = ", ".join(f"{s} {n}" for s, n in c.most_common() if s not in NOT_OUTSIDE)
        print(f"  {path:<45}{outside(c):>4}  {srcs}")
    budgets = sum(outside(c) for p, c in paths.items() if group(p) == 1)
    schools = sum(outside(c) for p, c in paths.items() if group(p) == 2)
    print(f"  {'(all budget pages)':<45}{budgets:>4}")
    print(f"  {'(all school pages)':<45}{schools:>4}")
    print(f"  {'(crawler loads, not in the counts above)':<45}{crawlers(day, by_day[day]):>4}\n")

# Summer camps: visits to the camps page, visits that opened a camp's own
# page, and reminders. Camp listings share one row (the name the browser sends,
# frontend/src/lib/visits.ts), apart from the other Localz listings only from
# the day that split shipped: before it a camp counted as /localz/r/:id.
CAMPS_PAGE, CAMP_LISTINGS = "/localz/camps", "/localz/r/:camp"
split_since = min((r["day"] for r in rows if r["path"] == CAMP_LISTINGS), default=None)


def camp_visits(day: str) -> tuple[int, int]:
    return tuple(outside(by_path[day].get(p, collections.Counter())) for p in (CAMPS_PAGE, CAMP_LISTINGS))


print(f"## Summer camps (outside visits, last {days} days)")
print(f"{'day':<16}{'camps page':>11}{'opened a camp':>15}")
camp_days = {day: camp_visits(day) for day in sorted(by_path)}
for day, (page, opened) in camp_days.items():
    if page or opened:
        print(f"{datetime.strptime(day, '%Y-%m-%d').strftime('%a %b %-d'):<16}{page:>11}{opened:>15}")
print(f"{'total':<16}{sum(p for p, _ in camp_days.values()):>11}{sum(o for _, o in camp_days.values()):>15}")
print("(opened a camp: visits that opened at least one camp's own page, counted once per visit; "
      + (f"counted from {split_since})" if split_since else "none counted yet in this window)"))
body, status = api_get("/camps/reminder-counts")
if status != "200":
    print(f"Reminders: couldn't be read (HTTP {status}; 404 means the deploy that adds them hasn't happened)")
else:
    counts = json.loads(body)
    print(f"Reminders set now: {counts['reminders']}, by {counts['people']} accounts, on {len(counts['camps'])} camps")
    for camp in counts["camps"][:15]:
        print(f"  {camp['reminders']:>4}  {camp['name']}")
    if len(counts["camps"]) > 15:
        print(f"  ... and {len(counts['camps']) - 15} more camps")
