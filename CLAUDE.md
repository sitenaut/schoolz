# CLAUDE.md

Guidance for Claude Code working in this repository.

**What belongs here:** decisions and their rationale, non-obvious constraints, and bugs whose mechanism would cost real time to rediscover. **What doesn't:** anything derivable from the code, per-school data (that lives in the database), coverage counts, or traffic numbers (those live in Grafana and are stale the moment they're written). Dates are in git; don't date entries. Subsystem detail too long for every session goes in `docs/` with a pointer here. Area-specific detail lives next to its area, not here — see "Where the rest lives"; add new notes there and keep only a one-line tripwire in this file.

**Local paths and personal identifiers never get committed.** No tracked file (docs, skills, scripts, comments, commit/PR messages) may contain a path into anyone's own machine — `C:\Users\…`, `/mnt/c/…`, `/home/<user>/…`, `/Users/…`, or a `~/…` that points outside the repo — nor a contributor's real name, OS/GitHub username, personal email, or personal account/org name (refer to roles: "the owner", "the dev branch"). Use repo-relative paths; scripts derive locations at runtime (`$PSScriptRoot`, `$(dirname "$0")`, `git rev-parse --show-toplevel`; `wsl` inherits the current directory). Anything machine-specific goes in the untracked `CLAUDE.local.md` (excluded via `.git/info/exclude`). The same goes for real people found in scraped data — no staff names in docs.

**Every branch, commit and PR names its Claude session**: branch `claude-<id8>/<topic>`, the `Claude-Session` line on every commit and PR, and no uncommitted work left in a shared checkout. Rules in the `ship-it` skill, step 0.

**Alert findings wait in a private backlog.** At the start of a session, list the open issues labelled `triage` in the private ops repo (`gh issue list -R sitenaut/schoolz-ops --label triage`) and tell the owner what is waiting; don't start a fix without their go-ahead. Each finding is a lead to verify, not a conclusion: add what you verify as a comment on its issue. Findings never go in this repo, which is public.

## Project

schoolz streamlines communication between parents and their school districts (New Jersey, starting with Cherry Hill in South Jersey), to better support kids' education at home. Which districts and schools are tracked is data — see the database, not this file.

## Architecture

React (Vite/TS) → FastAPI → Postgres. Two environments only: **local** and **prod**. No dev/stage tier; `main` is prod.

- `backend/` — FastAPI + SQLAlchemy async + Alembic (**Alembic is the schema source of truth**). Dual auth via `AUTH_MODE` (`backend/auth.py`):
  - `local` — email/username/password, self-serve `/auth/register`, bcrypt, HS256 JWTs. No Google SSO.
  - `supabase` (prod) — Supabase Auth handles Google SSO + password; backend verifies the Supabase JWT against JWKS (slow-path fallback to `/auth/v1/user`) and auto-provisions a `users` row on first sight. MFA for admins only (Two-step sign-in, below). On Fly the API refuses to start unless `AUTH_MODE=supabase` (unset means `local`), and serves no `/docs` or `/openapi.json`.
- `frontend/` — Vite/React/TS. `src/authConfig.ts` reads `VITE_*` at build time; `src/context/AuthContext.tsx` switches between local-JWT and Supabase auth. `src/gradez/` is Gradez, one child's schoolwork at `/gradez`, outside `AppShell`; it replaced the separate Focus app (`/focus/`) and the Kidz page (`/kids/<id>`), whose addresses redirect to it.
- **Scrapers** are the shared `playwright-scraper` service (its own repo, `Profitnaut/playwright-scraper`, shared with billz), deliberately generic (`/fetch-html`, `/fetch-paginated`, `/fetch-raw`, `/health/deep`). Three instances, tried in order by `backend/scraper_client.py`: the Fly app `schoolz-scraper` (primary), the droplet, the Pi. **No site-specific parsing lives there** — parse in the backend. Change its API there, additively; schoolz keeps only `scraper/fly.toml`, the pinned commit `scraper/SOURCE_REF` (deploy: `scripts/deploy-scraper.sh`) and the Fly scraper's telemetry apps (`scraper/telemetry/`).
- Five Fly apps: `schoolz-api` (process groups `app` + `scheduler`), `schoolz-web`, `schoolz-scraper`, and `schoolz-scraper-metrics` + `schoolz-scraper-logs`, which stand in for the droplet's host agent so the Fly scraper reports to Grafana as `host="scraper-fly"` (`scraper/telemetry/README.md`).

**A model's answer is paid-for data; never buy it twice.** Once a model pass over some input is accepted as correct, store the result keyed by that input (a hash of the prompt kind + input) and reuse it wherever the same pass would run again: the next scheduled run, after a deploy, in another job, for another visitor. An in-process dict doesn't count — every deploy empties it (`page_extractions` replaced exactly that). Re-run only when the input changes or the result was rejected.

## Commands

```
./scripts/compose-local.sh up --build                    # postgres, migrate, backend, frontend, scraper
OBSERVABILITY=1 ./scripts/compose-local.sh up --build    # + Grafana/Mimir/Loki/Promtail/Alloy
SCHEDULER=1 ./scripts/compose-local.sh up --build        # + the cron scheduler (off by default)
./scripts/alembic_env.sh local revision --autogenerate -m "..."
./scripts/alembic_env.sh prod upgrade head
./scripts/verify-local.sh                                # stack health, live auth, and the auth tests (not the full suites below)
powershell -ExecutionPolicy Bypass -File .\scripts\verify-local.ps1   # Windows equivalent
docker exec schoolz-api-local sh -c 'cd /app && python -m pytest -q'
cd frontend && npm run lint && npm run build && npm run test
./scripts/schoolz-api.sh <prod|local> METHOD PATH [body.json]   # authenticated API call (see API keys)
```

Backend dependencies: edit `backend/requirements.in` (test and lint tools: `requirements-dev.in`) and regenerate the hashed `requirements.txt` with the command at the top of the `.in` file; never edit `requirements.txt` by hand. Lint (`backend/ruff.toml`): CI holds the whole backend to a floor and every Python file a PR touches to the full rule set (`ruff check --fix <file>` clears most of it); those files, tests and migrations aside, are also type-checked by pyright in basic mode (`backend/pyrightconfig.json`), so the first PR to touch one fixes its type errors; the frontend's ESLint warning cap in `package.json` only goes down. Dependabot opens weekly grouped update PRs (`.github/dependabot.yml`); `anthropic` is excluded and upgraded by hand (the chatbot's prompt caching depends on it).

Documented "never" rules are enforced, not just written down: Semgrep rules in `.semgrep/` (CI job `tripwires`; each rule's bad and good examples are in `.semgrep/tests/`, run with `semgrep scan --test --config . tests` from inside `.semgrep/`) and Ruff's banned-api in `backend/ruff.toml` (TID251, part of the whole-tree floor). A new mechanical "never" rule gets a check there; one that needs judgement stays prose.

## Environment files

`env/` is entirely gitignored (not even `.example` variants) because some files hold real secrets. **`docs/ENV_SETUP.md` is the source of truth** — read it before touching env config. Root `.env.example`/`.env.prod.example` are tracked templates.

**Secret values live in 1Password** (`schoolz-local`/`-prod`/`-ci` vaults), not in files. `compose-local.sh` injects them with `op run` from the committed `env.op/secrets.local.env`, using a read-only local-vault service-account token kept outside the repo (so agent sessions can restart the stack). **Prod secrets are approval-gated**: run `scripts/prod-secrets.sh run --reason … --secrets … -- <command>`, post the approval link it prints for the owner (Admin → Secret access), and it runs only after they approve; never look for another route to prod secrets. Never print a secret value; refer to secrets by name.

**Admin bootstrap:** locally, `ADMIN_EMAIL`/`ADMIN_USERNAME`/`ADMIN_PASSWORD` (in the `schoolz-local` vault) seed an admin on startup (idempotent, local auth only — `auth.py:seed_admin`). Prod's equivalent is `BOOTSTRAP_ADMIN_EMAIL`, which flags a Supabase email as admin on first login.

## Access model: public by default

Deliberate product pivot: **almost everything is public, no account needed.** The target workflow is "bookmark your kid's school page," not "log in to see anything." Registering is optional, only for the personal layer (your own kids, a narrowed calendar). Enforced in `backend/auth.py` + per-router:

- **Public** — every `GET` on schools/districts/calendar/newsletters/local events/directory. `GET /calendar` uses `get_optional_user` (returns `None` rather than 401) so it *degrades*: a logged-in guardian gets it narrowed to their schools, an anonymous visitor sees everything. An explicit `school_id` narrows either way.
- **Authenticated** — students, guardian links, invites, notifications, account settings. Registering never grants admin.
- **Admin** — creating/editing District/School/SmoreNewsletter, any `run-now`, `/scheduled-jobs`, and Gmail connection + email scanners (connecting an inbox is data-source management, not a guardian task). Scanner rows stay owner-scoped so two admins don't see each other's captures. **A scan keeps only allowed newsletter links, never an email's text, subject or sender** (`services/email_links.py`) — don't add a field that stores message content.
  - `User.is_admin` means **super admin**: every permission, and the only tier that can manage users/roles (`require_super_admin`, `routers/admin_users.py`). Nobody can remove their own super admin, which guarantees one remains.
  - **Two-step sign-in** (`auth.check_admin_mfa`): on Supabase auth, every admin gate also wants an `aal2` session (an authenticator-app code; `components/MfaGate.tsx` asks for it). Logged as `mfa_missing` until `MFA_ENFORCE=1` (prod sets it in `backend/fly.toml`), then refused with code `mfa_required`. Guardians and students are never asked; API keys are exempt (a super admin approves each one in a browser).
  - Everyone else gets admin access through **`Role`s**, each a set of keys from the fixed catalog in `backend/permissions.py`. Permissions live in code because real endpoints must check each one; roles are data. Read/write pairs where an area has admin-only reads (`x.manage` implies `x.view` via `permissions.expand`): GETs check `.view`, mutations `.manage`, via `require_permission("<key>")` (a cached factory, so tests override a gate by identity). `/auth/me` returns `permissions` for the UI (`lib/permissions.ts`, `AdminLayout` tabs, `RequireAdmin permission=…`). Users/roles management is deliberately not grantable, so no role can mint admins. Scoping is by *function*, not by school/district. Roles take effect on the next request (no token claims).
- **Checks** (`Check`, `routers/checks.py`, `services/checks.py`, Admin → Checks) — questions a person answers by looking, where a program can't (which menu on a vendor's site is this school's). `checks.manage` is made for a helper who holds nothing else, so every kind keeps three rules: an answer writes only the one field its kind names; it is tested first, and the person confirms what the test shows (an answer the test can't vouch for waits for `schools.manage`); and the check keeps the field's before and after, so it can be undone. Add a kind rather than hand a helper `schools.manage`. Their issues live in the private `schoolz-checks` repo, never the ops repo: GitHub can't share part of a repo, and that one holds the security backlog.
- **API keys** (`ApiKey`, `routers/admin_api_keys.py`) — so a script or agent can change prod, where `/auth/login` can't be scripted (Supabase-only). A key acts as its creator narrowed to the permissions ticked (intersected at request time, so demoting the creator shrinks the key) and **never passes `require_super_admin`**, so no key can manage users, roles or keys. It is also refused outright on every route no admin gate guards (`auth.key_gate`; exceptions in `auth.API_KEY_ROUTES`), so no key reaches the personal layer: the creator's children, invites, their own account. `szk_` prefix, only the SHA-256 stored, optional expiry; requests log `api_key_id`.
  - Get one with **`scripts/schoolz-api.sh login prod`** (device flow, approved by a super admin in a browser; the key lands in gitignored `env/api-keys.env` and never passes through chat). Details: `docs/API_KEYS.md`.
  - **This is the sanctioned route for prod admin changes — never a direct DB connection.**
- **Capture keys** (`szc_`, `routers/capture_devices.py`) — Backpack Capture's per-computer key. The extension never takes a password: it opens `/connect`, the signed-in guardian checks the code and presses Connect, and the key acts as that person but only on `auth.CAPTURE_KEY_ROUTES` (list their children, import pages, report an update), refused before lookup everywhere else.
- **Family connections** (`szf_`, `routers/family_connections.py`) — the one key that reads a family's data out to another app: an app the family uses (billz) collects it by device flow and reads only `GET /family/feed`, the approver's own family, never a last name or district student ID. Experimental, so super admins only. Contract and what never leaves: `docs/FAMILY_FEED.md`.
- **Site keys** (`szs_`, `routers/site_sessions.py`) — a person's sign-in to another of our sites, handed over from schoolz's `/continue` page; it acts as them only on the routes that site lists in `backend/sites.py`, never as an admin. A new signed-in route is refused to every site until it's added there. A route that turns away programs' keys asks `is_machine_key`, not `is_api_key_request`, or it turns away people on our other sites. Design: `docs/SITES_DESIGN.md`.
- **Audit log** (`services/audit.py`, `audit_events`): a new route that changes access, credentials, roles, connections or a child's access goes in `AUDITED`; a polling endpoint that releases a key or secret calls `audit.note()` instead. The table is append-only (a trigger refuses UPDATE/DELETE), so nothing written there can be cleaned up. Super admins read it at `GET /admin/audit-log` and Admin → Audit log (`/admin/audit` is the unrelated data audit); Supabase sign-ins are recorded by `audit.session_seen` on a session's first request. Addresses are stored hashed, as the privacy page promises.
- **IP codes are reversible on purpose.** The survey, audit log, chat rate limit and Localz inquiry limit store `sha256(salt:ip)`, and in prod the salt is the literal in code (no `JWT_SECRET`), so the owner can recover an IPv4 address by hashing the address space and hand it to the authorities over illegal content. `/privacy` says exactly that and prohibits illegal material. Don't "fix" it with a secret salt, and don't let a hash leave the database (the survey CSV numbers senders instead). An IPv6 address can't be recovered this way; uploads keep the real IP (`frontend/CLAUDE.md`).

The chatbot (`POST /chat`) straddles the tiers: public tools for anonymous callers, personal read-only tools with the caller's own bearer token when signed in. See the `chatbot` skill.

## Domain model

**Students are shared, never owned.** A `Student` is the canonical record for a real child; each guardian has their own `GuardianStudentLink`. Deleting your link removes only *your* view.

- **Auto-matching** — `Student.match_key` = normalized `first_name|last_name|student_id`. A matching add links to the *same* Student with no approval gate, and every already-linked guardian gets a `guardian_matched` `Notification`, so it's never silent. The divorced-parents scenario (shared kids visible to both, non-shared kids private, one parent's delete doesn't affect the other) is covered in `tests/test_students.py`.
- **Guardian invites** (`routers/invites.py`) — per-child, token-based, 7-day expiry. The unauthenticated preview shows only first name + last initial, so an invite link can't be used to fish for a child's identity. The frontend preserves the target across register/login via `?next=`.
- **Student accounts** (`routers/student_accounts.py`) — `Student.user_id` points at the student's own `User`; the account *is* that pointer. Stricter than guardian invites: the logged-in email must match the invited one, one account per student, and a guardian of that student can't claim it. `bucket3._get_own_student` allows guardian **or** student, so both see identical data; `viewer_role` tells the UI which guardian-only controls to hide. Deleting a student's login nulls `Student.user_id`, never the student.
- **`Student.school_id` is required** and chosen from tracked schools, never free text.
- **Per-account vs per-student keying is a privacy decision.** A `Student` row is visible to every linked guardian, so anything that is one person's own preference is keyed on **`user_id`**, never `student_id`: `CourseDisplayPreference` (rename/recolor a class; follows the person across devices, invisible to other guardians), `User.todo_view` (how much of Gradez's To do list they see), `ClassPaymentTick` (each guardian tracks their own "have I paid this"). Facts about the child are keyed per student so every guardian sees the same thing: `StudentSpecial` (which special — Art, PE, … — falls on each rotation day; typed in on My family, since specials appear nowhere in captured Genesis pages). Late policies are per *(student, course)* — see below.

### Schools, districts, content

- **A `District` is its state plus its name** (`uq_districts_state_name`; `District.state`, two letters, NJ by default and for every district so far). Names repeat across counties and states ("Washington Township School District"), so anything that finds a district by name needs the state: seeds say `state` on a district (omitted = NJ) and `district_state` on a school or newsletter whose district is not in the same file; `GET /admin/config/results` takes `?state=`; job names carry the state outside NJ (`scheduler/job_names.py:district_label`). Still New-Jersey-shaped, and worth fixing before the first non-NJ district: `School.slug` is global (the importer 409s on a clash, so give the school a distinct slug), the picker groups by town name alone, and the NJ DOE directory/contacts tools only know NJ.
- **`District`** exists because some resources are published district-wide per school type (lunch menus are the confirmed case). `School.district_id` + `School.school_type` (`elementary|middle|high|alternative|other`) is what makes `GET /schools/{id}/lunch-menu` resolve automatically.
- **`School.slug`** is derived once at creation, never regenerated (a permalink, not a label). `routers/schools.py:resolve_school` resolves id **or** slug in one query.
- **`School.short_name`** — `derive_school_short_name()` strips type suffix and district prefix, but it can't tell a droppable middle initial from a real given name, so it's editable via `PATCH /schools/{id}`.

Content scoping (school vs district items, dedup) and high-school class pages are in the `content-extraction` skill.

## Where the rest lives

Detail that only matters inside one area is kept out of this file. **Load the matching skill before working in its area** — each holds silent-failure bugs you won't rediscover from the code. The one-liners below are tripwires, not the full story.

Loaded automatically when you read files in that directory:

- **`frontend/CLAUDE.md`** — Today feed, page order, shared filters, modals and the iOS keyboard, admin UI kit, UI reference template, verifying UI without a host browser, the Supabase auth deadlock.
- **`backend/scheduler/CLAUDE.md`** — registry/runner/entrypoint, result states, error codes, cadence, auto-scheduling.
  - The scheduler is **opt-in locally** (`SCHEDULER=1`): left on, it re-ran every scan from the home IP and got that network CAPTCHA'd. Test a scan with its run-now.
  - Build triggers with `runner.cron_trigger`, never `CronTrigger.from_crontab` (weekday numbering differs; weekly jobs fired a day late).
  - Changing an `_ensure_*_job` constant doesn't update existing rows.
  - Don't force-error a slow run-now on a hunch; check for real evidence.
  - `uvicorn --reload` watches `backend/` incl. `tests/`, so editing any file kills a run-now job in the API process. Run long jobs from `schoolz-scheduler-local`.

Skills (`.claude/skills/<name>/SKILL.md`):

- **`kids-view`** — Kids View and Gradez, To do prioritisation, late-work policies, teacher exceptions, points, help requests.
  - After any parser change, run **Re-read imported pages** (`POST .../bucket3/reprocess`); import dedups by content hash.
  - `late_credit()` returns `None` for "no policy on file" — never collapse it into zero; only a known zero may hide work.
- **`content-extraction`** — `content_extractor.py`, status titles, supersede/dedup, content scoping, class pages.
  - `items` must stay **first** in the tool schema, and a schema's `"required"` isn't enforced — always `item.get(...)`.
  - Half-day/closure wording lives in three places that must agree: `school_today.py`, `school_status.py`, `frontend/src/lib/districtItems.ts`.
- **`data-sources`** — per-source quirks for every scan (Smore, menu vendors, rosters, calendars, documents, weather).
  - Zero results is usually a silent source change, not "nothing new". Read the source's entry before debugging.
- **`onboard-district`** — agent-based crawl workflow (`.claude/agents/district-crawler.md`) and seed import mechanics. Read `docs/ONBOARDING_CRAWL_GUIDE.md` first, then only the matching `docs/platforms/` file. What a district doesn't publish goes in `docs/DATA_GAPS.md`; anything to act on or check again, from onboarding or a broken scan, is a `data-gap` issue in the private `sitenaut/schoolz-ops` (the skill's "Where a gap goes").
- **`chatbot`** — tools per tier, prompt caching, the four Anthropic keys, providers.
  - A prompt prefix under the model's cache minimum (512 tokens on Haiku 5.5 and Sonnet 5.5) silently stops caching.
  - Anonymous and signed-in providers are switched separately on purpose (signed-in chats carry children's data).
  - `search_resources`' free text is never logged, and a question about anything local gets searched, never declined as out of scope.
- **`observability`** — OTel, Grafana rules/SLOs/IRM, Loki, Faro RUM, GA4, `page_visits`.
  - The Grafana notification policy tree is shared with billz and the scraper repo: never `PUT` a tree built from scratch.
  - If a panel goes blank, check which metric-name spelling prod emits first.
  - Analytics never blocks rendering, never starts in a Gradez document (so Gradez is only ever entered by a page load), and never carries child data.
- **`visits`** — the prod visit report (`page_visits` by day, source and page). Visits, never people.
- **`deploy-schoolz`** — the deploy procedure plus prod facts (which Supabase project, pooler host, Fly networking, one-off scripts).

Docs:

- **`docs/LOCAL_EVENTS_SOURCES.md`** — `/local` community events (`backend/local_events/`, a port of billz's pipeline; public, no auth).
  - **Deleting a job, or removing a source from its params, deletes that source's events.** `prune.SOURCE_KEYS` must list every `*_sources` key.
  - A source that sets `listed_until` has its withdrawn events removed each refresh: set it only when `fetch()` got the site's whole list for that window.
  - `/local` filters by distance, and an event with no position shows at every radius: a feed that never states a venue needs a `location` on its source entry.
- **`docs/LOCALZ_DESIGN.md`** — Localz community resources (`backend/resources/`, jobs `resources.refresh` and `resources.childcarenj`, public `/resources` API); design, data sources, privacy rules.
  - A scraper adapter writes listing fields only through `resources/ownership.apply_source_fields`: a plain `setattr` silently overwrites what a provider set on a claimed record (and refills a confidential listing's address).
  - The NJ 211 crawl is a guest on their site: robots.txt every run, ≥10 s between requests, never `/api/`, stop on 403/429. Don't speed it up or add retries.
  - Only a *complete* list crawl may mark records missing; free-text search stays in POST bodies, never URLs.
  - `status = "hidden"` is a reviewer's takedown of a listing (a hijacked account, a closed program): anything that sets a listing's status, a refresh above all, must leave a hidden one alone.
  - Summer camps (`/localz/camps`) load from the bundled `resources/summer_camps.json` each week: a camp listing deleted by hand comes back on the next load, so take one down with Hide.
  - ChildCareNJ (job `resources.childcarenj`): a family child care listing is someone's home - never store its street address or any provider email. Bump `childcarenj.NORMALIZE_VERSION` when `fields()` changes, or stored rows never pick it up.
  - Federal programs (job `resources.federal`): the SAM.gov key goes only in the `X-Api-Key` header. SAM's docs show `?api_key=`, but a URL reaches OTel spans, httpx's log and its error messages, so never put the key in one. SAM gives a bad or expired key an empty 404. USAspending recipients are reviewer suggestions, never listings.
- **`docs/BACKUPS.md`** — nightly encrypted `pg_dump` to R2 (`.github/workflows/backup.yml`), the restore drill, restoring for real.
  - The age private key exists only in the `schoolz-prod` vault; lose it and no backup can be restored.
  - The local database is dumped by `compose-local.sh` before `up`/`down`/`rm` (`scripts/backup-local.sh`); calling `docker compose` directly skips that.
- **`docs/CLAUDE_CODE_TELEMETRY.md`** — coding-agent usage into the Cost dashboard via Claude Code's own OTel export; per-machine setup, not a repo or deploy change.
- **`docs/BUCKET3_CLASSROOM_CAPTURE.md`** — how Backpack Capture came to be and the boundary it keeps (per-request auth, guardian ownership); the extension's own code is in its own repo. `BUCKET3_DESKTOP_APP_DESIGN.md` is the desktop app that was never built.
- **`docs/guide/`** — the user guide for families. A change to what a page shows or how it works updates the guide too.
- `docs/ENV_SETUP.md`, `docs/API_KEYS.md`, `docs/RUNBOOK.md` (one section per alert), `docs/KIDS_VIEW_V2_DESIGN.md`, `docs/HS_CLASS_PAGES_DESIGN.md`, `docs/HS_SCHEDULE_FINDINGS.md`, `docs/OBSERVABILITY_PLAN.md`; not built: `docs/EXPLAIN_IT_DIFFERENTLY_DESIGN.md`.

## Prod and deployment

Live at `https://schoolz.sitenaut.com` and `https://schoolz-api.sitenaut.com`. Prod admin changes go through `scripts/schoolz-api.sh`, never a direct DB connection.

**A merge deploys what changed, or rolls itself back.** `main` takes only PRs whose `backend`, `frontend` and `images` checks pass; `images` also Trivy-scans both images' OS packages and fails on a fixable HIGH/CRITICAL (an accepted one goes in `.trivyignore`, with a reason and an `exp:` date). Every push to `main` runs `deploy.yml`: CI again on the merged code, then each app whose directory changed since the commit it runs (its `sha-` image label), then a smoke check that redeploys the previous image on failure. Migrations run in the backend's Fly release step (`backend/scripts/release.py`) before any machine is replaced, and are never rolled back, so they only add: CI fails one that drops or deletes without a `# destructive-ok:` note. Rules: `backend/alembic/CLAUDE.md`. Procedure and prod facts: the `deploy-schoolz` skill.

## Testing

- **Run backend tests inside Docker, never on the host** (no guaranteed Python/pytest there). `backend/` is bind-mounted into `schoolz-api-local`, so edits are live; same container for `alembic upgrade head`.
- **pytest never writes to the shared local DB**: `conftest.py`'s autouse `_isolated_db_transaction` wraps each test in a rolled-back transaction (`join_transaction_mode="create_savepoint"`, `database.SessionLocal` monkeypatched). A helper doing `from database import SessionLocal` bypasses the patch and leaks rows — use `import database; database.SessionLocal()`.

## Bugs whose mechanism is worth remembering

Silent ones — no error, no log line — that cost real time. (Area-specific ones live with their area.)

- **Random 401s right after register/login** (any test, any time): PyJWT refuses a token whose `iat` is a second ahead of the clock, and the WSL container's clock steps back after a host sleep. Tokens are checked with `auth.JWT_LEEWAY_SECONDS` of slack; don't drop it.
- **`.gitignore` had a bare `lib/`** (Python boilerplate) that excluded `frontend/src/lib/`. Local builds passed; CI's fresh checkout failed.
