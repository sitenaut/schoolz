# Environment setup

schoolz has two environments: **local** (docker compose, local Postgres, local
username/password auth) and **prod** (Fly.io, managed Postgres, Supabase auth
with Google SSO + email/password).

The whole `env/` directory is gitignored (see `.gitignore`) — nothing in it is
ever committed, including `.example` files, because some of these files hold
real secrets. This doc is the source of truth for what to create by hand.

## Secrets live in 1Password

Secret values are kept in 1Password vaults, not in files: `schoolz-local`,
`schoolz-prod`, `schoolz-ci`. Each item is an API Credential titled exactly
as its env var, so its reference is `op://<vault>/<NAME>/credential`.

- **Local:** `scripts/compose-local.sh` runs compose under `op run` with
  `env.op/secrets.local.env` (committed, references only), so values exist only
  in that process's environment. Sign in first: `eval $(op signin)`; a session
  ends after 30 idle minutes. `SCHOOLZ_SECRETS=file` falls back to plain
  `env/db.local.env` + `env/secrets.local.env` while those still exist.
- **Unattended local runs (agent sessions, phone):** a 1Password service account
  with read-only access to the `schoolz-local` vault only. Create it at
  1password.com (Developer → Service Accounts), then save its token where
  `compose-local.sh` looks, outside the repo and any synced folder:
  `mkdir -p $HOME/.config/schoolz && chmod 700 $HOME/.config/schoolz`, write the token to
  `$HOME/.config/schoolz/op-local-token`, `chmod 600` it. Override the location with
  `SCHOOLZ_OP_TOKEN_FILE`. Revoke it from 1password.com if it leaks. It must
  never see `schoolz-prod` or `schoolz-ci`.
- **Add a secret:** create the item (`op item create --vault schoolz-local
  --category "API Credential" --title NAME 'credential[password]=…'`, or add it
  to an env file and re-run `scripts/op-import-env.py`, which skips existing
  items), then add its line to `env.op/secrets.local.env`. A variable the
  backend or scheduler reads also needs a line in that service's
  `environment:` block in `docker-compose.yml`: only variables named there
  reach the container.
- **Prod / CI:** the vault is the master copy; Fly secrets and GitHub Actions
  secrets are still set from it by hand. Change a value in the vault first.
- **Prod secrets need an approval** (`scripts/prod-secrets.sh`): no session, human
  or agent, holds a standing prod credential. `scripts/prod-secrets.sh run
  --reason "why" --secrets NAME,NAME -- <command…>` asks the API for access
  (`routers/admin_secret_requests.py`), prints a link and a short code, and
  waits. A super admin opens **Admin → Secret access** (on a phone is fine),
  checks the code, reads the reason, the exact command and the secret names, and
  taps Approve or Deny. On approval the API hands over an unlock key once; the
  script decrypts the prod service-account token in memory and execs that exact
  command with `OP_SERVICE_ACCOUNT_TOKEN` set (the API key is stripped from its
  environment; the script refuses to run if the approved command differs from
  what it asked). An approval is single-use and expires in 5 minutes; requests
  expire after 10. Every request and answer is kept in the Secret access log
  (no values in it). Neither side alone opens the vault: the machine holds only
  the encrypted token (`$HOME/.config/schoolz/op-prod-token.enc`, or
  `SCHOOLZ_OP_PROD_TOKEN_FILE`) and the key to it is the Fly secret
  `SECRETS_UNLOCK_KEY` on `schoolz-api`.
  - **One-time setup** (at a terminal, because it prompts): create a service
    account at 1password.com with **read-only** access to `schoolz-prod` only,
    then run `scripts/prod-secrets.sh init`. It asks for the token (hidden),
    encrypts it, and sets `SECRETS_UNLOCK_KEY` on `schoolz-api` (restarting its
    machines). Re-run it to rotate the token or the key. Revoke the service
    account at 1password.com to cut access outright.
  - **A second machine: copy the file, don't re-run `init`.** There is one
    unlock key, so `init` on one machine leaves every other machine's file
    undecryptable ("Could not decrypt the prod token with the unlock key").
    Copy `op-prod-token.enc` from a machine where it works (e.g.
    `tailscale file cp`) to the same path, mode 600; it is useless without an
    approval. After a rotation, copy it to every machine again.
  - The approver is only as safe as their reading of the command: it sees prod
    secrets for as long as it runs. A session cannot approve itself — API keys are
    refused by the decision endpoints.
- The CLI: install `op` (1Password CLI 2.x) on your PATH. Never echo a value;
  `op run` masks them in output.

**Adding a variable the backend reads?** List it in `backend/settings.py`
too (its kind, and which deployed processes need it). The API and scheduler
check every listed variable at start-up and log `settings_validation_failed`
naming what is missing or malformed; with `SETTINGS_ENFORCE=1` they refuse
to start instead.

The env files below still hold the **non-secret** config. The secret-holding
files (`db.local.env`, `secrets.local.env`, `secrets.prod.env`, `db.prod.env`)
are listed for what each variable means; their values belong in the vault.

Create `env/` at the repo root with these files:

## env/base.env
Shared, non-secret defaults.
```
DATABASE_NAME=schoolz
DATABASE_USER=schoolz
PUBLIC_WEB_URL=http://localhost:5173   # prod: https://schoolz.sitenaut.com (set in backend/fly.toml [env])
PUBLIC_API_URL=http://localhost:8000   # prod: https://schoolz-api.sitenaut.com (same) - used to build the Gmail OAuth redirect URI
# POSTGRES_HOST_PORT=5433              # optional, local only: host port for the Postgres container when 5432 is already taken (default 5432)
```

## env/auth.local.env
```
AUTH_MODE=local
```

## env/auth.supabase-prod.env
```
AUTH_MODE=supabase
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_JWT_AUDIENCE=authenticated
BOOTSTRAP_ADMIN_EMAIL=you@example.com   # this email becomes admin on first Supabase login
```

## env/db.local.env
```
POSTGRES_PASSWORD=<pick-anything-locally>
```

## env/db.prod.env
```
DATABASE_URL=postgresql://...           # from your managed Postgres provider
DATABASE_SSL_MODE=require
```

## env/frontend.local.env
```
VITE_API_URL=http://localhost:8000
VITE_AUTH_MODE=local
```

## env/frontend.prod.env
Not used directly by compose — prod frontend env is baked in at build time via
`frontend/fly.toml`'s `[build.args]` (the Supabase URL/publishable key there
are meant to be public). Keep this file only if you want a local record of
what those build args should be.

## env/secrets.local.env
```
JWT_SECRET=<any long random string, local-only>
GRAFANA_PASSWORD=<admin password for the local Grafana UI>

# Optional: seeds a default admin user on backend startup (local auth mode
# only, idempotent - skipped if a user with this email/username already
# exists). Leave any of the three unset to skip seeding entirely.
ADMIN_EMAIL=admin@example.com
ADMIN_USERNAME=admin
ADMIN_PASSWORD=<a real password, min 8 chars>

# Shared secret between backend and the scraper service (any random string).
SCRAPER_API_KEY=<any long random string>

# Local events (/local) scrape JS-heavy sites through the shared
# playwright-scraper droplet first (stealth + extra waits), falling back to the
# scraper above; every other scan tries it second (backend/scraper_client.py).
# The key is billz's RECIPE_SCRAPER_KEY. Leave it unset to use only the local
# scraper; URL defaults to https://scraper-droplet.profitnaut.com.
LOCAL_EVENTS_SCRAPER_KEY=
LOCAL_EVENTS_SCRAPER_URL=

# Localz federal programs (job resources.federal, docs/LOCALZ_DESIGN.md,
# "Federal programs adapter"): the owner's personal SAM.gov public API key
# (sam.gov -> Profile -> Account details), in the schoolz-local vault; in
# prod a Fly secret on schoolz-api. It expires every 90 days, and the job
# then warns resource_key_expired: renew it on sam.gov, update 1Password and
# the Fly secret. Unset, the job skips SAM and still reads USAspending, which
# needs no key. Sent only in the X-Api-Key header, never in a URL (URLs reach
# traces and logs).
SAM_GOV_API_KEY=

# Gmail OAuth (for the email parser - "Connect Gmail" on /admin/email). NOT needed
# for Smore newsletter scanning (/admin/newsletters), which needs no Google
# credentials at all. See README.md's "Gmail OAuth" step for how to create these
# in Google Cloud Console; register <PUBLIC_API_URL>/gmail/callback as the
# redirect URI.
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
# Encrypts stored Gmail tokens at rest (backend/crypto.py) and signs the Gmail
# connect state (a key derived from it). Comma-separated Fernet keys, newest
# first. Unset locally is fine: tokens are stored plain and the state falls back
# to JWT_SECRET. Deployed, Gmail connect answers 503 until it is set. Prod: run
# scripts/new-encryption-key.sh yourself (vault first, then the Fly secret),
# then encrypt existing rows on the scheduler machine:
#   fly ssh console -a schoolz-api --process-group scheduler -C "python /app/scripts/encrypt_secrets.py --apply"
# Lose every key and each Gmail connection has to be made again.
# The Localz saved services profile is encrypted with a key derived from it
# and is never stored plain: with no key (the local default) "Save to my
# account" is hidden and PUT /me/saved-answers answers 503. Losing every key
# makes every saved profile unreadable.
# ENCRYPTION_REQUIRE=1, once nothing is plain any more, makes a missing key or
# a plaintext row an error instead of a fallback.
DATA_ENCRYPTION_KEYS=

# Every model call outside the chatbot: newsletter extraction, scans,
# translation, the kids view. In prod this is the scheduler's key - the API
# process swaps in ANTHROPIC_API_KEY_INTERACTIVE at startup when that is set
# (backend/main.py), so person-triggered work and unattended scans are two
# keys with two spend limits. Unset, both processes share ANTHROPIC_API_KEY.
ANTHROPIC_API_KEY=
ANTHROPIC_API_KEY_INTERACTIVE=
# Local only. When set, the local scheduler container (SCHEDULER=1) uses this
# instead of ANTHROPIC_API_KEY, so onboarding a district (import it, then
# run-now every job to prove the scans work; see the onboard-district skill)
# is its own line in the Anthropic console with its own spend limit. Not
# used in prod: prod's scheduler keeps ANTHROPIC_API_KEY.
ANTHROPIC_API_KEY_ONBOARDING=

# Chatbot (services/chat_providers.py). Its own Anthropic key keeps the
# public chatbot's spend separate from newsletter extraction; falls back to
# ANTHROPIC_API_KEY. CHATBOT_MEMBERS_ANTHROPIC_API_KEY, when set, is used for
# signed-in turns instead, falling back to CHATBOT_ANTHROPIC_API_KEY. The Gemini/DeepSeek/Qwen keys each enable that provider
# in /admin -> Chatbot (provider switch + side-by-side compare); unset, a
# provider shows as "no API key on server". Use paid-tier keys: signed-in
# chats carry children's grades/schedules, and free tiers may retain prompts.
# DeepSeek and Qwen both speak the same OpenAI-compatible wire format Gemini
# does (services/chat_providers.py:OpenAICompatibleProvider) - DeepSeek's key
# is from platform.deepseek.com, Qwen's from Alibaba Cloud's DashScope
# console (international region - the mainland endpoint 403s these keys).
# In prod these are Fly secrets on schoolz-api:
#   fly secrets set CHATBOT_GEMINI_API_KEY=... -a schoolz-api
CHATBOT_ANTHROPIC_API_KEY=
CHATBOT_MEMBERS_ANTHROPIC_API_KEY=
CHATBOT_GEMINI_API_KEY=
CHATBOT_DEEPSEEK_API_KEY=
CHATBOT_QWEN_API_KEY=
# Outbound email (services/mailer.py): Localz provider decisions, codes and
# check-ins. Gmail SMTP with the same Google account that sends sign-up mail
# (Supabase's SMTP settings); SMTP_PASSWORD is a Google *app password* for it
# (Google account -> Security -> App passwords; needs 2-Step Verification).
# Unset, nothing is sent and mail waits in the outbox (the hourly
# email.outbox job warns email_not_configured). Prod: schoolz-prod vault, then
#   fly secrets set SMTP_USERNAME=... SMTP_PASSWORD=... -a schoolz-api
# The scheduler process group reads the same secrets.
SMTP_USERNAME=
SMTP_PASSWORD=
# Optional: SMTP_HOST (smtp.gmail.com), SMTP_PORT (587), MAIL_FROM (defaults
# to SMTP_USERNAME; another address needs Gmail "Send mail as"),
# MAIL_FROM_NAME (schoolz), MAIL_REPLY_TO.
```

## env/secrets.prod.env
Real secrets. In CI, this file is *materialized* from GitHub Actions
environment secrets (see `.github/workflows/migrate.yml`) — you generally
don't need to hand-create it except for a one-off local run against prod.
```
DATABASE_URL=postgresql://...
SUPABASE_SERVICE_ROLE_KEY=<service_role key - server-side only, never in the frontend>
# ^ also needed as a Fly secret on schoolz-api: DELETE /auth/me uses it to
#   remove the Supabase Auth identity along with the local user row. Without
#   it the local row is still deleted (the deletion is logged as partial).
```

## Running locally

```
cp .env.example .env   # optional, for ad hoc `docker compose` without the wrapper script
./scripts/compose-local.sh up --build
```

## Observability (local: metrics only; prod: Grafana Cloud)

Backend/scheduler push OpenTelemetry metrics via OTLP/HTTP. Locally, Alloy
receives that OTLP push (`alloy/config.alloy`, port 4318) and forwards to
Mimir; logs still go Promtail → Loki as before. Off by default; turn on with:

```
OBSERVABILITY=1 ./scripts/compose-local.sh up --build
```

That sets `OTEL_EXPORTER_OTLP_ENDPOINT=http://alloy:4318` plus
`OTEL_TRACES_EXPORTER=none`/`OTEL_LOGS_EXPORTER=none` (no local Tempo/Loki-via-OTLP
yet, so traces/logs aren't pushed locally — only metrics).

Grafana: http://localhost:3001 (login `admin` / `GRAFANA_PASSWORD` from the
`schoolz-local` vault, or browse anonymously — anonymous admin access is enabled
for local convenience only, never do this in prod). Datasources and a starter
"schoolz backend overview" dashboard are auto-provisioned from `grafana/provisioning/`.

**Prod (Grafana Cloud)** is live: the API and scheduler export whenever
`OTEL_EXPORTER_OTLP_ENDPOINT` is set (`backend/telemetry.py`), with
`OTEL_EXPORTER_OTLP_HEADERS` beside it (`backend/settings.py` wants both or
neither), as Fly secrets on `schoolz-api` built from the vault items
`OTEL_EXPORTER_OTLP_ENDPOINT`, `SCHOOLZ_OTLP_INSTANCE_ID` and
`SCHOOLZ_OTLP_TOKEN` (the header format, `%20` included, is in
`docs/OBSERVABILITY_PLAN.md` 2f). Faro RUM, the
`grafana_ro` read-only Postgres datasource and the dashboards/alerts
(`grafana/cloud-dashboards/`) are covered in the `observability` skill;
`docs/OBSERVABILITY_PLAN.md` is the original plan.

**Grafana sync** (`scripts/grafana_sync.py`, see `docs/RUNBOOK.md`) takes its
credentials from the prod vault through `prod-secrets.sh`, with both
`env.op/grafana.prod.env` and `env.op/grafana-sync.prod.env` (the command is at
the top of the second); the GA key is a 1Password document it reads itself.
Without the vault it falls back to `env/secrets.prod.env`:

```
GRAFANA_URL=https://<stack>.grafana.net
GRAFANA_TOKEN=<service-account token, Admin - also drives the IRM API>
GRAFANA_ALERT_EMAIL=<optional; defaults to schoolz-info-email's current address>
GRAFANA_CLOUDWATCH_ACCESS_KEY_ID=<optional; a read-only IAM user's key, never an admin's>
GRAFANA_CLOUDWATCH_SECRET_ACCESS_KEY=
GRAFANA_GA_SERVICE_ACCOUNT_FILE=env/<service-account-key>.json   # optional
GRAFANA_GA_PROPERTY_ID=<numeric GA4 property id, not the G-... measurement id>
ANTHROPIC_ADMIN_API_KEY=<optional; names workspaces and keys on the Cost dashboard>
GRAFANA_PC2_WEBHOOK_TOKEN=<optional; the alert-triage webhook, grafana_sync.py:sync_triage>
```

The Google Analytics pair makes a `schoolz-ga` datasource (the stack's Infinity
plugin signing in as that service account) and fills the GA panels on the User
experience dashboard. The service account needs the Google Analytics Data API
enabled in its project and **Viewer** on the GA property (GA Admin → Property
access management) - no Google Cloud role. The key file stays in `env/`.

Without the CloudWatch pair the datasource and the Alexa-skill alerts are
skipped, nothing else changes. The IAM user needs `cloudwatch:GetMetricData`,
`cloudwatch:ListMetrics`, `cloudwatch:DescribeAlarms*`, `logs:DescribeLogGroups`,
`logs:GetLogGroupFields`, `logs:StartQuery`, `logs:StopQuery`,
`logs:GetQueryResults`, `logs:GetLogEvents`, `ec2:DescribeRegions` and
`tag:GetResources`.

`scripts/compose-local.sh` sources `env/base.env`, `env/auth.local.env`,
`env/frontend.local.env` (in that order — later files win; with
`SCHOOLZ_SECRETS=file`, then `env/db.local.env` and `env/secrets.local.env`)
and then runs `docker compose -f docker-compose.yml -f docker-compose.local.yml`,
under `op run --env-file env.op/secrets.local.env` unless secrets come from files.

## Running Alembic against an environment

```
scripts/alembic_env.sh local revision --autogenerate -m "..."
scripts/alembic_env.sh prod upgrade head
```

## Upload bot check (Cloudflare Turnstile)

`/upload` is the one place a stranger can put a file on the server, so a file
upload must pass a Turnstile challenge. A widget has two halves, both from the
Cloudflare dashboard (Turnstile → Add widget, hostname = the public site):

- **Site key** — public. `VITE_TURNSTILE_SITE_KEY` in `frontend/fly.toml`
  `[build.args]`; locally `TURNSTILE_SITE_KEY` (compose passes it to the build).
- **Secret key** — `TURNSTILE_SECRET_KEY` on `schoolz-api` (a Fly secret, value
  in the `schoolz-prod` vault).

With no secret the backend **skips the check locally and refuses file uploads
in prod** (`APP_ENV=prod` → 503), so a lost secret can never silently turn the
protection off — and both halves must be set before a prod deploy of this
feature, or uploads stop working. Link submissions are not challenged (the
chatbot's submit tool posts them with no browser). To exercise the real widget
locally, use Cloudflare's published always-pass test pair: site key
`1x00000000000000000000AA`, secret `1x0000000000000000000000000000000AA`.

## Google Analytics (GA4)

The only value is the **Measurement ID** (`G-XXXXXXXXXX`), which is public: set
`VITE_GA_MEASUREMENT_ID` in `frontend/fly.toml` `[build.args]`. Empty = analytics
off (local, tests). No secret is needed; a Measurement Protocol API secret or a
Data API service account would only be required for server-side events / an
in-app dashboard, neither of which exists.

`lib/analytics.ts` only ever loads on the production hostname (`VITE_PUBLIC_WEB_URL`)
and never for automation (`navigator.webdriver`, which covers the prerender pass).

Campz reports to a property of its own, `VITE_GA_CAMPZ_MEASUREMENT_ID` in the
same place (empty until Campz is at its own address). Set it up as below, and
also turn **Enhanced measurement off** (Admin → Data streams → Web →
`campz.sitenaut.com`): its outbound-click event would report the address of
the camp someone chose, and Google must never learn that (`docs/SITES_DESIGN.md`).

**One-time GA console setup** (dimensions and filters aren't retroactive):
1. Admin → Data streams → Web → `schoolz.sitenaut.com`. Copy the Measurement ID.
2. Admin → Data settings → Data retention: set event data retention (2 or 14 months). Data collection: leave Google signals off.
3. Admin → Custom definitions → create **user-scoped**: `town`, `district`, `school_type`, `auth_state`, `schools_picked`. **Event-scoped**: `school_slug`, `route`, `method`, `surface`. Per-school views: Explore → event `school_view` by `school_slug` (and `surface`: today / school_page / class_page).
4. Admin → Data streams → Configure tag settings → Define internal traffic is not needed (traffic is flagged in-browser as `traffic_type=internal`). Instead: Admin → Data settings → Data filters → the built-in **Internal Traffic** filter → set to **Active** (it starts in Testing and excludes nothing until switched).
5. Admin → Events → mark as key events: `sign_up`, `schools_picked`, `action_absence`.
6. Admin → Product links → Search Console links → link the schoolz property, so queries appear beside on-site behavior.

**Keeping your own visits out:** open `https://schoolz.sitenaut.com/?internal=1` once on each browser/device you test with (`?internal=0` undoes it). Admin accounts are flagged automatically on login. Verify in GA Realtime, not the daily reports.
