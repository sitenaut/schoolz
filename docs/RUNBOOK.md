# Operations runbook

How schoolz tells a person something is wrong, and what to do about each alert.
Every alert's `runbook_url` points at its heading in this file, so the headings
below are alert uids - don't rename one without renaming the rule.

Everything here is generated and pushed, never clicked together:

```
python3 scripts/build_grafana_alerts.py       # rules + the SLO list  -> grafana/cloud-dashboards/alerts.json
python3 scripts/build_grafana_slos.py         # SLO definitions       -> slos.json
python3 scripts/build_grafana_dashboards.py   # dashboards            -> schoolz-*.json
python3 scripts/grafana_sync.py --dry-run     # then without --dry-run
```

Start at the **schoolz / Operations** dashboard: what needs action, what is only
context, how each SLO stands, and whether every process is alive.

## The model

An alert answers one question before anything else: *does a person need to do
something, and how soon?* That answer is the `tier` label, and it is the only
thing routing looks at.

| tier | means | goes to | repeats |
|---|---|---|---|
| `page` | someone is being failed right now | IRM, "schoolz page" chain: important notification rules, again after 15 min unacknowledged | hourly while firing |
| `ticket` | real, but it can wait for daylight | IRM, "schoolz ticket" chain: default notification rules, once | daily |
| `info` | a trigger worth knowing; nothing to do on its own | email, one per alert name, batched | weekly |

Separately, `scripts/grafana_sync.py:sync_triage` copies every alert on the
shared stack to the triage desk's webhook (the first route in the tree, with
`continue`), so the routing above is unchanged by it.

`kind` says what sort of thing fired, which is what decides the tier:

| kind | what it is | default tier |
|---|---|---|
| `slo` | an error budget is burning - a promise is being broken | `page` if visitors feel it now, else `ticket` |
| `symptom` | a visible failure with no SLO behind it (the scheduler stopped) | `page` or `ticket` |
| `cause` | explains a symptom (a slow route, a failing scraper, memory) | `info`, unless it predicts an outage |
| `event` | something happened and nothing is wrong (a signup) | `info` |

Causes are informational on purpose. When the API is failing you get one
actionable alert (the availability SLO) and an email naming the route - not two
pages for one problem. If a cause fires with no symptom, the system absorbed it.

`component` (`edge`, `api`, `prerender`, `scheduler`, `scans`, `scraper`, `llm`, `auth`,
`database`, `backup`, `alexa`, `growth`) is for filtering and grouping; IRM alert groups
are per alert name + component.

**Managing an alert as informational vs actionable** is therefore one word:
change its `tier=` in `scripts/build_grafana_alerts.py` and sync. In an
incident, do it in the Grafana UI (rules are deliberately editable there) and
bring the change back to the builder afterwards, or the next sync reverts it.

Quieting things: acknowledge or silence the alert group in IRM, or add a silence
in Grafana Alerting matching `app=schoolz` plus the `alertname`/`component`. A
planned deploy window is a silence on `tier=page`.

## SLOs

28-day rolling windows, defined in the `SLOS` list in
`scripts/build_grafana_alerts.py` (one source for the objective and its alerts).

| SLO | objective | counts as good | deliberately excluded |
|---|---|---|---|
| API availability | 99.5% | a request answered without a 5xx | `/prerender` (own SLO), CORS preflights |
| API latency | 95% within 1s | a visitor's interactive GET under 1 second | `/chat`, `/admin/*`, scraper and job routes - slow by design; calls made for crawlers and programs (`traffic="automated"`) |
| Prerender for crawlers | 99% | a `/prerender` request that returned a page | - |
| Scan runs | 99% | a run that didn't end in `error` (warnings are finished runs) | skipped runs |

Each has two burn-rate alerts. **Fast** (14.4x over 1h and 5m, or 6x over 6h and
30m) means the month's budget is gone in about two days. **Slow** (3x over a day,
or 1x over three days) means it won't last the window. Both need a minimum
number of requests in the window, because overnight one failure in five requests
is a 20% error rate and nobody should be woken for it.

Only fast burn on API availability pages. Everything else is a ticket: a slow
crawler or a failing scan is real, and none of it is worth 3 AM.

Known blind spot: a counter series that first appears already at 1 is not seen
as an increase, so the *first* error of a new kind/code can be missed by the
scan SLO. `schoolz-job-failing` reads the database instead and has no such gap.

## What is not covered

- **The web container** (nginx) emits nothing. Its health is inferred from RUM
  and from the outside probe.
- **Postgres** itself (connections, disk) is only visible from the app's pool.
- **CloudWatch** rules exist only when the sync is given a read-only key
  (`GRAFANA_CLOUDWATCH_*`, from the prod vault through
  `env.op/grafana-sync.prod.env`); without it they're skipped.

## Alerts

### schoolz-site-unreachable
A Synthetic Monitoring check (`schoolz-web` on the site root, `schoolz-api` on
`/ready`, which answers only when the database does) is failing from every probe location. First
question: are the app's own alerts quiet? If `schoolz-api-down` and the
availability SLO are fine, requests aren't reaching the app - check DNS, the
certificate (`fly certs show`) and Fly's status page. If they're firing too,
this is the same outage seen from outside; work that one.

The checks live only in the Grafana UI (Testing & synthetics); the rule matches
their job names, so renaming one unwatches it - `schoolz-probe-silent` exists
to say so. Keep the API check's timeout above `/ready`'s 2 s database wait, or a
slow database reads as a timeout instead of a 503.

The API has two health endpoints. `/health` is liveness: it never touches the
database, and Fly's machine check uses it, so a deploy whose machine doesn't
answer it fails before taking traffic. `/ready` returns 503 unless the database
answers within 2 s; outside probes and the deploy smoke check use it.

### schoolz-api-down
No API machine has reported telemetry for 10 minutes. One machine is always kept
running, so either none is up or export broke. Check `fly status -a schoolz-api`
and the app logs; if machines are healthy and serving, the problem is the OTLP
secret or the gateway, not the site - downgrade your urgency accordingly.

### schoolz-scheduler-down
The scheduler process has not stamped `scheduler_heartbeats` in about 10
minutes; no scan is running and nothing will fail to tell you. The rule reads
the database through the Postgres datasource, not telemetry, so it means the
process is gone or stuck, not that export broke (Admin → Overview shows
"Scheduler seen" too). `fly status -a schoolz-api` (process group `scheduler`),
then its logs. An OOM kill shows as a restart loop - see `schoolz-memory-high`.
If the rule is in an error state instead, the datasource can't reach the
database (or `grafana_ro` lost its grant on `scheduler_heartbeats`).

### schoolz-slo-api-availability-fast
Visitors are getting server errors at a rate that empties the budget in days.
The `schoolz-route-5xx` email names the route. API dashboard → errors by route,
then the trace for one failing request. Only about 1 in 5 requests that start
their own trace (crawlers, API keys) keeps it; a visitor's request and every job
run always do, and the `unhandled_error` log line has the traceback either way.
If it started with a deploy, roll back first and diagnose second.

### schoolz-slo-api-availability-slow
A steady trickle of 5xx. Same path as the fast alert without the urgency: find
the route, find the exception in Loki (`service_name="schoolz-api"`, level error).

If the errors are 503s with `db_pool_busy` lines, nothing is crashing: something
is asking for more than the database connections can serve. Count requests by
`route` and `traffic` for the hour. One route far above the rest is a page
sending too many requests at once; every route up together is a crawler, and
Faro's `browser_userAgent` and `browser_viewportWidth` say which (label it in
`frontend/src/lib/prerenderReady.ts`). `rate_limited` lines mean
`backend/anonymous_rate_limit.py` is already slowing an address; if there are
none, the crawler is using many. Their addresses are only in the web app's live
log (`fly logs -a schoolz-web`), so look while it is still running.

### schoolz-slo-api-latency-fast
### schoolz-slo-api-latency-slow
More than 5% of visitors' interactive GETs are taking over a second. It reads
`schoolz_http_interactive_get_duration_seconds{traffic="visitor"}`, which the
API records itself: calls a page makes while rendered for a crawler (the
nightly `prerender.warm` above all) are `traffic="automated"` and don't count,
nor are routes only a program asks for (`/sitemap.xml`, the family feed:
`main._AUTOMATED_CLIENT_ROUTES`).
`schoolz-route-slow` names the route, but on the request histogram, which
can't tell the two apart, so it stays quiet during the warm-up. Usual causes, in order: a cold machine (compare with cold-start
count), one route's query plan (trace → SQL spans), the database pool
(`schoolz-db-pool-saturated`).

### schoolz-slo-prerender-fast
### schoolz-slo-prerender-slow
Crawlers and link previews are getting errors instead of pages. `/prerender`
drives headless Chromium through the scraper, so check the scraper first
(`schoolz-scraper-failing`, `schoolz-scraper-silent`), then the route's own
errors. It serves stale cache when a re-render fails, so a 500 means there was
no cache to fall back on.

### schoolz-slo-scans-fast
### schoolz-slo-scans-slow
Scan runs are ending in `error` faster than the budget allows. Scans dashboard →
failures by error code. One code across many kinds is infrastructure (scraper,
database, LLM provider); one kind is a site that changed.

### schoolz-no-scans
The scheduler is alive but nothing has run for 13 hours. Check `/admin` → Jobs:
are jobs enabled, and does the scheduler log show them being loaded on reconcile?

### schoolz-backup-stale
The backup has not reported a success in 30 hours, so the newest dump in the
bucket is at least a night old. It checks every 6 hours and dumps when the last
dump is 10 hours old, so this means several runs in a row failed or never
started. `gh run list --workflow backup.yml` shows which (GitHub disables
schedules in a repo with no commits for 60 days); the failed step's log names
the cause. Fix it, then
`gh workflow run backup.yml` - the alert clears on the next success. If the dump
step passed and only "Report success to Grafana" failed, the backup exists and
the problem is the OTLP secrets. `docs/BACKUPS.md` has the rest.

### schoolz-job-stuck
A run of this kind has been in flight for over an hour. Don't force-error it on
a hunch - a long run that checkpoints is healthy. Look at the run's
`last_progress_at` and the scheduler log for that job before touching it. The
nightly `prerender.warm` is left out: it always runs over an hour, and has
`schoolz-prerender-warm-stuck` instead. So is `resources.refresh`
(`schoolz-resources-refresh-stuck`).

### schoolz-resources-refresh-stuck
The Localz refresh has been running for over 8 hours. Most days it takes about
50 minutes; once a week it crawls NJ 211's whole list at 10 seconds a request,
about 6.5 hours, and its result then says `list_crawl: complete`. Check the
run's `last_progress_at` and `log_excerpt`
(`scripts/schoolz-api.sh prod GET /scheduled-jobs/<id>/runs`): pages still
being counted means the list has grown, not that the run is stuck. Never speed
the crawl up (`docs/LOCALZ_DESIGN.md`).

### schoolz-prerender-warm-stuck
The nightly prerender warm-up has been running for over 3 hours; it normally
takes 35-115 minutes from 10:40 PM Eastern. Its run's `log_excerpt` and
`last_progress_at` (`scripts/schoolz-api.sh prod GET /scheduled-jobs/<id>/runs`)
say whether it is still rendering. Still progressing usually means each render
got slow (the API, or the prerender's own browser); no progress means the
reaper should clear it within 45 minutes.

### schoolz-job-failing
This specific job's last two runs both errored. `/admin` → Jobs → Runs has the
stage and traceback. One failure is a flaky site; two is a changed layout, a
dead URL, or a source that now blocks us.

A site refusing us (`source_blocked`) is left to the next alert.

### schoolz-source-blocked
A site is refusing a kind of scan: its last two runs were both `source_blocked`.
One alert per kind, with how many jobs; `/admin` -> Jobs has which. Pages keep
showing what was stored, so the cost is stale information, not a gap.

Read the site's robots.txt first, and count what we ask of it: too many requests,
too fast, is the usual reason, and asking for less is the fix
(`services/digitalsports.py` waits out the vendor's `Crawl-delay` and stays away
for a day after a refusal). If it still refuses, ask the site's owner for
permission or link to it instead. Never answer a refusal with another address or a
browser's user agent.

### schoolz-memory-high
A process is within 15% of its machine's memory. For the scheduler the next
event is an OOM kill that abandons the running scan. Find what's running
(`schoolz_job_in_flight`), and if this is the new normal, raise the machine size
in `backend/fly.toml` and the limit in the alerts builder together.

### schoolz-db-pool-saturated
Every connection in a process's pool (3 + 1 per API machine, 4 + 2 for the
scheduler) has been checked out for 10 minutes. On the API a request waits 5
seconds for one, then gets a 503 "busy" with `Retry-After` (log line
`db_pool_busy`; the page retries once); a scan waits 30 and fails
`db_pool_timeout`. A burst of page loads is the usual cause on the API: the
three lists every page asks for are cached for anonymous visitors
(`services/public_lists.py`), and so is a school's own page for a minute
(`school_page_cache.py`), so check for a crawler loading the app itself
(requests tagged `traffic="automated"`, see the latency SLO above). Look for one slow query in traces, or a code path
holding a session across a network call. Don't just raise the pool: all
processes share the session pooler's 15 connections (the sum is in
`backend/database.py`), and going over turns waits into `EMAXCONNSESSION` 500s.

### schoolz-llm-truncated
A model reply hit `max_tokens`. For extraction this has produced zero items from
a full newsletter while the run looked fine. The `purpose` label says which
call; re-run the affected scan after raising the cap or shrinking the chunk.

### schoolz-scraper-silent
A scraper (`primary` = the Fly `schoolz-scraper`, `fallback` = the droplet,
`residential` = the Pi) has failed `/health/deep` for 15 minutes; the scheduler
asks every 5 minutes. For the primary, `fly status -a schoolz-scraper` and
`fly logs -a schoolz-scraper`; the others are in the shared scraper repo's
RUNBOOK. Scans fall back to the next scraper meanwhile. Not firing at all while
the scheduler is down: that has its own alert.

### schoolz-probe-silent
Fewer than two uptime checks are reporting, so part of the site has no outside
watcher. Open Testing & synthetics → Checks: a check was deleted, disabled,
renamed away from `schoolz-web` / `schoolz-api`, or never saved.

### schoolz-auth-stalled
A visitor's auth check never resolved and they saw the Reload fallback. This is
the supabase-js lock deadlock's signature - see "Supabase auth deadlock" in
`frontend/CLAUDE.md`. Any recent change touching `AuthContext` or `apiFetch` is the suspect.

### schoolz-chatbot-unavailable
Chat questions are getting "the assistant isn't available right now". The
`chatbot_provider_unavailable` log line carries the provider's own message.
"You have reached your specified API usage limits" is the chat key's monthly
spend limit: raise it in the Anthropic console (public and signed-in chat have
separate keys - see the `chatbot` skill). Otherwise a revoked key, or the
provider's status page; /admin → Chatbot can switch providers meanwhile.

### schoolz-alexa-errors
The Alexa skill's Lambda is failing invocations. Its CloudWatch log group has
the traceback; the Operations dashboard shows whether it's every call or a few.

### schoolz-traffic-spike
The API answered far more page requests in 30 minutes than it ever does on an
ordinary day (`TRAFFIC_SPIKE` in the alerts builder has the limits and what
normal is). The `traffic` label says which kind:

- `visitor`: a real rush, or a crawler that looks like a person. Faro tells them
  apart (`observability` skill): people arrive on phones, on one or two pages,
  from a post; a crawler has one browser and window size, a new session for every
  page, and walks through every school. For a crawler, add a rule to
  `isCrawlerLoad` (`frontend/src/lib/prerenderReady.ts`).
- `automated`: a crawler already recognised, or something rendering pages in a loop.
  Not watched while the nightly `prerender.warm` runs and for 30 minutes after: it
  makes more requests than the limit by itself.

A rush on one school is what `backend/school_page_cache.py` absorbs. One address
asking too much is refused by `backend/anonymous_rate_limit.py`, which logs
`rate_limited` (refused requests still count here).
Nothing to do if no SLO alert is firing and it is people.

### schoolz-route-5xx
Context for an availability burn: which route, how many. Nothing to do if the
SLO alert isn't firing.

### schoolz-route-slow
Context for a latency burn: which route's p95 is over 2.5s. It reads the request
histogram, which can't tell the nightly warm-up's renders from visitors, so it
stays quiet while `prerender.warm` runs and for 30 minutes after.

### schoolz-cache-too-small
A response cache (`services/response_cache.py`) was handed an entry bigger than
its limit, so it holds nothing for that request and recomputes it every time.
The `response_cache_entry_too_big` log line names the cache and the size: raise
that cache's `max_entry_bytes` (and `max_total_bytes`) where it is built, after
checking the machine's memory has room. It is logged once per cache per process,
so it comes back after every deploy until fixed.

### schoolz-scraper-failing
Over 30% of schoolz's calls to one scraper failed for reasons that are the
scraper's (timeouts, 5xx, a full queue's 503), counted in `scraper_client.py`.
Callers retry and fall back, so this often costs nothing - the scan SLO says
whether it did. Persistent on the primary, it means the Fly machines are too
small for the burst (`MAX_CONCURRENCY` in `scraper/fly.toml`) or sites are
blocking its address.

### schoolz-scan-warnings
More than half of a kind's runs in a day "fetched fine, found nothing". For a
kind that usually finds something, that is what a redesigned site looks like.
For kinds that are mostly empty by nature, raise the threshold or drop them from
the rule rather than learning to ignore the email.

### schoolz-parse-issues
A parser is dropping an unusual amount of content from scans that succeed. The
`code` and `job_kind` labels say where; the `parse_issue` log lines carry a sample.
For `smore.scan` `unclassified_block` (Mondays, after the weekly Smore scans),
render a sampled `url` and read the `data-block-type` at that `position`: a
type that is only ever decoration belongs in `smore_parser._DECORATIVE_BLOCK_TYPES`,
anything else is content the parser can't read.

### schoolz-queue-wait
Scans are waiting over five minutes for a concurrency slot. Either too many jobs
share a minute (check hand-made jobs' cron) or one long job is holding a slot.

### schoolz-llm-spend
Token use over 24h is more than double a heavy day. A loop re-extracting the
same content or a translation backfill both look like this; the Scans dashboard
splits tokens by purpose.

### schoolz-auth-slow
The client-side auth check is slow without outright stalling. Same family as
`schoolz-auth-stalled`, earlier.

### schoolz-user-created
Someone registered. Nothing is wrong.

### schoolz-alexa-throttled
The Lambda hit a concurrency limit. Not expected at this traffic.

### schoolz-newsletter-stale
Some newsletters with an enabled, recurring scan job have missed their weekly
scan; the Scans dashboard lists them. One-issue links (`run_once`) and disabled
jobs are not counted.

### schoolz-vision-backlog
Image or PDF blocks have been waiting on vision extraction for a day - usually
one the model can't read, or a source that refuses server-side fetches. Each
scan retries pending blocks from the last 14 days and warns while they fail;
after that they are given up on and drop out of the count.

## Adding an alert

1. Add it to `rules()` in `scripts/build_grafana_alerts.py` with a tier, kind
   and component. If nobody would act differently at 3 AM it isn't `page`; if
   nobody would act at all it's `info`.
2. Write the summary so it reads correctly on a lock screen, using the series'
   own labels (`{{ $labels.job_kind }}`) and value.
3. Add a heading here named after its uid.
4. Build, `--dry-run`, sync.
