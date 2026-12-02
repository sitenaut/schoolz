# schoolz

**One public, bookmarkable page per school.** schoolz pulls together the school-day information parents currently have to hunt for across a district website, each school's own site, Smore newsletters, and whatever a particular school happens to email out — bell schedules, lunch menus, the calendar, absence and busing procedures, after-school care, staff contacts — and presents it consistently, the same way, for every school. It started with Cherry Hill Public Schools in South Jersey and has grown to other New Jersey districts; which ones are tracked is data in the database, not code.

It's free, open source, and built to be handed to a district: everything in this repo (the data model, the scans, the tests) is aimed at feeding clean, source-attributed data into a public tool a school district could adopt or point parents to directly. See `docs/DISTRICT_COMMUNICATION_REPORT.md` for the pitch aimed at a district, and `docs/DATA_GAPS.md` for the technical detail behind it.

Almost everything is public and needs no account — the point is "bookmark your kid's school page," not "log in to see anything." Registering is optional, only for linking your own kids so the app can add their schools automatically, and for Gradez (below).

What's on it:

- **Today** — one card per school: is there school today, a half day or a closure, bell times, lunch, buses, and who to call.
- **School pages, Calendar, Lunch and a staff Directory**, plus **Local** (`/local`, community events nearby), seasonal guides and **Budgets** (`/budgets`, every New Jersey district's budget from state Department of Education files).
- **Localz** (`/localz`) — community resources for families: food, housing, utility, health and family help, searchable with no account and no questions asked. An optional eligibility check runs in the browser: the answers stay on the device unless a signed-in visitor chooses to save them to their account (`docs/LOCALZ_DESIGN.md`).
- **A chat assistant** that answers from the same public data, and, for a signed-in parent, about their own kids.
- **Gradez** (`/gradez`, signed-in families only) — one child's schoolwork: what's due, grades, schedule and teachers. It is filled by **Backpack Capture**, a separate Chrome extension that reads the Google Classroom and Genesis parent pages the parent's own Chrome is already signed into, only when they ask it to (or turn on automatic updates), and sends them only to schoolz, into that child's record, which only the child's guardians (and the child, if given a login) can see (privacy policy at `/backpack-capture/privacy`).
- The main public pages in English, Spanish, Chinese, Korean and Hindi.

**Using schoolz?** The user guide for families is [`docs/guide/README.md`](docs/guide/README.md).

## Architecture

```
React (Vite/TS) frontend  →  FastAPI backend  →  Postgres
                                   │
                                   ├─ scheduler process (recurring scans: cron + Postgres advisory locks)
                                   └─ scraper service (Playwright/Chromium, generic fetch-html)
```

- **`backend/`** — FastAPI + SQLAlchemy (async) + Alembic. Dual auth mode: `local` (email/username/password, for local dev) or `supabase` (Google SSO + email/password, for prod).
- **`frontend/`** — Vite + React + TypeScript. No component framework beyond React itself; a small hand-rolled design system in `frontend/src/styles.css` and `ui.css`.
- **`scheduler/`** (inside `backend/`) — a separate long-running process, not the API. Every recurring data source (school websites, Smore newsletters, the district calendar feed, lunch menus, transportation pages, local events, Localz listings, etc.) is a `ScheduledJob` row with a cron expression; the scheduler reconciles against that table every 30 seconds, so adding or editing a job needs no restart. `GET /scheduled-jobs` (admin) and the Admin → Scans page (`/admin/scans`) show every job's schedule, last result, and next run.
- **Scraper** — the shared, deliberately generic Playwright service `playwright-scraper` (its own, private repo; `/fetch-html`, `/fetch-paginated`, `/fetch-raw`). All site-specific parsing lives in the backend (`backend/services/`, `backend/local_events/`, `backend/resources/`), so the scraper is reusable for any district's site. `scraper/` here holds only the Fly config, the pinned commit and the Fly scraper's telemetry apps.
- **`backend/mcp_server.py`** — an [MCP](https://modelcontextprotocol.io) server exposing schoolz's public data as tools for Claude/Gemini/ChatGPT, mounted directly into this same app at `/mcp`. See "Using schoolz from an AI assistant" below.
- Two environments only: **local** (Docker Compose, local Postgres, local auth) and **prod** (Fly.io, managed Postgres, Supabase auth). No dev/stage tier.

For the data model, the access rules and the decisions behind them, read `CLAUDE.md` at the repo root. How each data source was found and parsed (Finalsite site quirks, Smore's block structure, district ICS calendar feeds, lunch menu vendors, etc.) is in `.claude/skills/data-sources/SKILL.md`, and adding a district in `docs/ONBOARDING_CRAWL_GUIDE.md`.

## Using schoolz from an AI assistant

schoolz's public data (schools and their day status, lunch menus, staff, documents, districts and their budgets, the calendar, newsletters, seasonal guides and Localz resources) is exposed as [MCP](https://modelcontextprotocol.io) tools at a single URL - no install, no API key:

```
https://schoolz-api.sitenaut.com/mcp
```

Add it as a remote MCP server / connector in Claude, Gemini, or ChatGPT and ask something like *"what's on the calendar for Bret Harte Elementary this week"* or *"does Chesterbrook have a lunch menu posted."* Exactly what a browser sees at [schoolz.sitenaut.com](https://schoolz.sitenaut.com) - nothing more, no login-gated data.

Two things worth knowing about how it behaves:

- **When something isn't tracked yet, the assistant is told to say so and suggest a fix** - ask the school to publish it, or hand schoolz a link to something that already covers it (a newsletter, a handbook, a flier). That's not a canned response; it's literally in the tool's result, aimed at the assistant relaying it to you.
- **There's a tool for submitting that link on the spot** (`submit_community_content`) - no login needed, but nothing goes live automatically; a schoolz admin reviews every submission first, same as filling out [schoolz.sitenaut.com/contact](https://schoolz.sitenaut.com/contact) by hand.

It's a thin, read-mostly layer over the same public API the website calls - see `backend/mcp_server.py` for the full tool list and how the advocacy-nudge wrapping works. Running it locally is just running the stack (below) and pointing your MCP client at `http://localhost:8000/mcp` instead.

## Running locally

Prerequisites: Docker, Docker Compose.

1. Create the `env/` directory at the repo root with the files described in **`docs/ENV_SETUP.md`** — that file is the source of truth for exactly what each one holds (none of `env/` is committed; some of it can hold real secrets). `compose-local.sh` needs `env/base.env`, `env/auth.local.env` and `env/frontend.local.env`. Secrets come from 1Password through `op run` (references in `env.op/secrets.local.env`); without 1Password, set `SCHOOLZ_SECRETS=file` and put them in `env/db.local.env` and `env/secrets.local.env`.
2. Start the stack:
   ```
   ./scripts/compose-local.sh up --build
   ```
   This runs Postgres, an Alembic migration step, the backend API, the scraper, and the frontend. The recurring-scan scheduler is off locally (it would re-run every scan from your own network); add `SCHEDULER=1` to start it, or run one scan with its run-now button. The scraper builds from the private `playwright-scraper` repo; without access to it, everything else still runs.
3. Open the frontend at **http://localhost:5173**. The backend API is at **http://localhost:8000** (`/health` for a quick check, `/docs` for the OpenAPI/Swagger UI).
4. Open Today (`/`) and pick your schools — no account needed. If you set `ADMIN_EMAIL`/`ADMIN_USERNAME`/`ADMIN_PASSWORD` (in the vault, or `env/secrets.local.env`), that admin account is seeded on backend startup (idempotent) and can sign in via the "Sign in" button to reach the Admin section — newsletters (`/admin/newsletters`), scheduled scans (`/admin/scans`), and config import/export (`/admin/config`, see below).

Optional local observability (Prometheus-style metrics + logs, viewable in Grafana):
```
OBSERVABILITY=1 ./scripts/compose-local.sh up --build
```
Grafana at http://localhost:3001. Prod sends its telemetry to Grafana Cloud instead (`docs/OBSERVABILITY_PLAN.md`).

### Running tests

```
docker exec schoolz-api-local sh -c 'cd /app && python -m pytest -q'
cd frontend && npm run lint && npm run build && npm run test
```

The backend tests run inside the backend container, against the same Postgres as the dev stack (not a separate test database), but each test is wrapped in its own transaction that's rolled back afterward, so nothing it creates persists — safe to run repeatedly with no manual cleanup. (If you're on a database with leftover rows from before this existed, `python backend/scripts/cleanup_test_data.py` sweeps them once.)

### Database migrations

Schema changes go through Alembic, targeting either environment:
```
./scripts/alembic_env.sh local revision --autogenerate -m "..."
./scripts/alembic_env.sh local upgrade head
./scripts/alembic_env.sh prod upgrade head
```
In prod they run on their own in each backend deploy (Fly's release step, `backend/scripts/release.py`). Migrations must only add; the rules are in `backend/alembic/CLAUDE.md`.

## Deploying to production

Production is two Fly.io apps (`schoolz-api`, `schoolz-web`) plus a managed Postgres, a Supabase project for auth, and the scraper service (step 4). This is a from-scratch checklist for anyone standing up their own instance (a fork, or a district's own deployment) — nothing here assumes you have access to the original author's infrastructure, apart from the scraper's private source repo (step 4).

### 1. Supabase (auth)
- Create a Supabase project.
- Enable the **Email** provider (with confirmations) and **Google** as an auth provider.
- For Google: create an OAuth client in Google Cloud Console, set its authorized redirect URI to `https://<your-supabase-project-ref>.supabase.co/auth/v1/callback`, and paste the client ID/secret into Supabase's Google provider settings.
- Under Auth settings, set the Site URL / Redirect URLs to your prod frontend origin (e.g. `https://schoolz-web.fly.dev`, or your custom domain once you have one).
- You'll need the project's URL and **publishable (anon) key** — these are safe to bake into the public frontend build (see step 3). Never put the **service_role** key anywhere client-side; it only belongs in backend secrets.

### 2. Database
- Provision a managed Postgres instance (Fly Postgres, Supabase's own Postgres product, or any other managed provider).
- Set `DATABASE_URL` (and `DATABASE_SSL_MODE=require` if your provider needs it) as a secret for both the migration step and the backend app.
- Run `./scripts/alembic_env.sh prod upgrade head` once by hand to confirm connectivity before wiring up CI.

### 3. Fly.io apps
- `fly apps create schoolz-api` and `fly apps create schoolz-web` (or your own app names — update the `app =` line in both `backend/fly.toml` and `frontend/fly.toml` if so).
- Generate a deploy token (`fly tokens create deploy`) and store it as a `FLY_API_TOKEN` secret in whatever CI you use (see step 5).
- Fill in the real Supabase URL and publishable key, your API and site URLs and your Turnstile site key in `frontend/fly.toml`'s `[build.args]` — these are baked into the static frontend bundle at build time, since it's a client-side app with no server to read env vars from at runtime. Its `[env]` names your hosts too (`BACKEND_INTERNAL_URL`, `CSP_REPORT_URL`, and `CSP_CONNECT_SRC`, which must list your API and Supabase origins or the browser blocks every call to them). In `backend/fly.toml`, set `PUBLIC_WEB_URL` and `PUBLIC_API_URL`.
- Set backend secrets on Fly (`fly secrets set -a schoolz-api ...`). `backend/fly.toml` sets `SETTINGS_ENFORCE=1`, so the API and scheduler refuse to start until every variable `backend/settings.py` marks as required for a deployed process is set: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `DATA_ENCRYPTION_KEYS` (comma-separated Fernet keys; `docs/ENV_SETUP.md`), `SCRAPER_URL`, `SCRAPER_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `TURNSTILE_SECRET_KEY` and `SECRETS_UNLOCK_KEY` (`scripts/prod-secrets.sh init` sets it). Add `BOOTSTRAP_ADMIN_EMAIL` for your first admin. Never set `JWT_SECRET` or `ADMIN_PASSWORD` there: they are local-only, and a deployed process refuses them. `backend/fly.toml` also runs the `scheduler` process group, so these secrets are shared by both, and it turns on `MFA_ENFORCE`, so admin pages ask for an authenticator-app code.
- First deploy manually from each of `backend/` and `frontend/` (`fly deploy`) to confirm both apps boot before relying on CI.

### 4. The scraper service
The scraper is the shared `playwright-scraper` service, a long-running headless-Chromium process that needs a host that stays up (prod runs it on an always-on Fly app, a droplet and a Pi). `scripts/scraper-source.sh` checks out the commit pinned in `scraper/SOURCE_REF` (the repo is private, so you need read access to it); build its Dockerfile anywhere you can run it continuously, or deploy it to Fly with `scripts/deploy-scraper.sh`. Point the backend and scheduler at it via `SCRAPER_URL` + a shared `SCRAPER_API_KEY` (sent as an `X-API-Key` header). It has no district-specific logic in it at all — every site's parsing rules live in the backend, so the same scraper instance works for any district you point this project at.

### 5. CI/CD (optional, but this repo ships workflows for it)
- **`.github/workflows/ci.yml`** — the pull-request gate: backend lint and tests on a fresh Postgres, single Alembic head, no migration that drops data without a `# destructive-ok:` note, frontend lint, tests and build, both Docker images built and started, a secrets scan and a dependency audit.
- **`.github/workflows/deploy.yml`** — on every push to `main`: CI on the merged code, then each app whose directory changed since the commit it runs, with a smoke check and automatic rollback. Migrations run inside the backend deploy, in the Fly release step (`release_command` in `backend/fly.toml`), with the app's own `DATABASE_URL`. Needs `FLY_API_TOKEN` in a `prod` GitHub environment.
- **`.github/workflows/migrate.yml`** — by hand only: `upgrade head`, `current` or `history` against prod. It materializes `env/secrets.prod.env` from the `prod` environment's secrets: `DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_URL`.
- **`.github/workflows/backup.yml`** — a nightly encrypted `pg_dump` to an R2 bucket; setup and restore in `docs/BACKUPS.md`.

### 6. Gmail OAuth (only needed for the admin email scanner)
Most of this app needs no Google credentials at all — Smore newsletter scanning, the district calendar feed, lunch menus, transportation, and every other public-data scan are plain HTTP fetches. Gmail OAuth is only for the admin-only email scanner: an admin connects an inbox that receives school emails, and a scan keeps only the allowed newsletter links it finds, never a message's text, subject or sender.
- Create a separate Google Cloud project + OAuth 2.0 Client ID, enable the Gmail API, and request only the `gmail.readonly` scope (this feature never sends, deletes, or modifies mail).
- Authorized redirect URI: `<your prod API URL>/gmail/callback`, matching exactly.
- Set `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` as backend secrets. `backend/settings.py` lists them as required when deployed, so set them or take them off that list.

### 7. Anthropic API key
Turning a Smore newsletter's raw blocks into structured events/deadlines/announcements uses Claude (vision for flyer images, then a structured tool-use call), and so do translation, the chat assistant and Gradez's suggestions. `ANTHROPIC_API_KEY` is required in a deployed process (`backend/settings.py`); the chatbot can have keys of its own (`docs/ENV_SETUP.md`). Locally it's optional: without it, Smore blocks are still fetched and stored, just not turned into calendar items automatically.

## Porting configuration to a new environment (e.g. local → prod)

Everything an admin sets up — tracked schools, districts, Smore newsletter links, bell schedules, SACC info, and every recurring scan those imply — can be exported from one environment and imported into another with one script, so a fresh prod database doesn't mean re-entering all of it by hand:

```
cd backend
python scripts/migrate_config.py \
  --source-url http://localhost:8000 --source-user <admin> --source-password <...> \
  --target-url <another local-auth instance> --target-user <admin> --target-password <...>
```

The script signs in with a username and password (`/auth/login`), which only exists in local auth mode, so it can't sign in to a Supabase-auth prod. To get configuration into prod, export to a file (`--dry-run --out export.json`, below) and import it with an admin API key: `scripts/schoolz-api.sh prod POST /admin/config/import export.json` (getting a key: `docs/API_KEYS.md`), or use the Import/export page.

There's also a UI for this — sign in as an admin and look for **Import/export** under the "Admin" section of the nav (bottom bar on mobile, left rail on desktop; `/admin/config` directly). It exports a downloadable JSON file and imports one back (paste it or choose the file), showing the same created/updated counts. The CLI script above is the same thing without needing a browser open on both environments — both are thin clients for two admin-only endpoints, `GET /admin/config/export` and `POST /admin/config/import` (`backend/routers/admin_config.py`), which never touch either database directly. Import goes through the exact same job-creation logic as the normal admin UI (setting a district's transportation URL still creates its `transportation.scan` job, a school's `website_url` still creates its staff-roster/documents/school-info jobs), so nothing about the imported data behaves differently from having entered it by hand. It's scoped to centrally-managed, already-public configuration only — never user accounts, linked students, or Gmail connections, which are personal to each environment.

It's idempotent (matched by district state and name, school slug, and newsletter URL), so it's safe to re-run after making more changes locally — a second run only touches what's different, and reports exactly how many rows were created vs. updated:

```
Import result:
  districts_created: 0
  districts_updated: 1
  schools_created: 28
  schools_updated: 0
  smore_created: 8
  smore_updated: 0
  smore_skipped: []
  sacc_created: 12
  sacc_updated: 0
```

Useful variations:
```
# Inspect what would be exported, save it to a file, without importing anywhere:
python scripts/migrate_config.py --source-url http://localhost:8000 \
  --source-user <admin> --source-password <...> --dry-run --out export.json

# Import a previously-saved file instead of pulling live from a source:
python scripts/migrate_config.py --in export.json \
  --target-url <a local-auth instance> --target-user <admin> --target-password <...>
```

Once the recurring scans this creates have run in prod at least once, everything that's *discovered* rather than admin-entered (staff directories, documents, lunch menus, calendar events, extracted newsletter content) will populate on its own — there's no need to port that part, only the configuration that makes those scans exist.

## What's here vs. what's next

For everyone, with no account, this app covers the two kinds of information every parent needs on a regular basis and that don't involve any student-specific data: **school processes and procedures** (bell schedules, lunch, absences, busing, after-school care) and **district/school events, initiatives, and deadlines**. Localz adds help for families in the same public, no-account way.

The third category — a child's actual educational world (assignments, teacher communication, grades) — was left out at first, on purpose: that data is sensitive, and the better long-term fix is the district giving parents access through its own systems. See `docs/DISTRICT_COMMUNICATION_REPORT.md` for that argument, aimed at a conversation with the district. That boundary was later revisited (`docs/BUCKET3_CLASSROOM_CAPTURE.md`), and the third category now exists only as an opt-in, personal layer: Backpack Capture reads the pages a parent's own browser is already signed into, sends them to schoolz under that child, and Gradez shows them to that child's guardians (and the child, if given a login). None of it is public or admin-managed, and every request is checked against the signed-in person's own children.

## License

Open source under the Apache License 2.0 (`LICENSE`), offered as a free service to families and school communities.
