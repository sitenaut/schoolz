# Localz — community resources for families in need (design)

**Status** (checked against the code; the sections below keep the design
history):

- **Built:** NJ 211 (job `resources.refresh`, daily, which also runs the
  eligibility reader), ChildCareNJ (job `resources.childcarenj`, weekly) and
  the federal programs adapter (job `resources.federal`, weekly: program
  text into `federal_programs`, NJ grant recipients into
  `federal_recipients` and the reviewers' "Possible missing providers");
  public browse and search (`routers/resources.py`: categories, search,
  types, nearby, by-ids, one listing), closest first measured on the device;
  the on-device "What am I eligible for?" sheet and the encrypted account
  save; the provider portal v1 with email (decisions, codes, the 90-day
  `resources.provider_checkin`, the `email.outbox` job) and reviewers' Live
  listings (edit, hide, delete); our own `localz` listings behind season
  volunteer places; `search_resources` in the chatbot; summer camps
  (`/localz/camps`, jobs `resources.camps` and `resources.camp_reminders`;
  see "Summer camps").
- **Not built:** `program_rules`, `poverty_guidelines`, `resource_locations`
  / `resource_service_at_location`, `resource_provenance`,
  `resource_category_map`, `resource_search_tallies` (no search analytics at
  all), `GET /resources/rules`, an income question, alerts,
  `page_extract_sources` / `csv_sources` / `hsds_sources` /
  `program_rule_watch`, anything that shows `federal_programs` text to
  families, cross-source dedup, the 12/18-month freshness
  thresholds, the "marked out of date, then taken down" policy that
  `/localz/providers` and the request form state, any reader for a
  provider's own website or feed (the choice is only a reviewer flag), a
  `help` event category, and "hide Localz from my menu".
- **Differs from the design below:** `backend/resources/` is one module per
  source (`nj211.py`, `childcarenj.py`) plus `refresh.py`, not a
  `sources/` / `normalizer.py` / `deduper.py` / `pipeline.py` / `prune.py`
  layout, and Test fetch covers local events only. Quick exit lands on the
  schoolz Today page, not another site. The landing page has no "Ask
  privately" button (the site-wide chat button serves), and Help Now lists
  211, 988, the NJ domestic violence hotline, the national text line and the
  child abuse hotline. "Something wrong?" is a link to `/contact` on the home
  page and each listing page, not a per-card link into
  `community_submissions`. Cards show no "Last confirmed"; the listing page
  shows the month and links to its source. "Ask to be listed" is on
  `/localz/providers` only, not the Contact page. Posted dates are tagged
  `community-help`.

Localz is a second "view" alongside
Gradez (`/gradez`): a lightweight app that helps people in South
Jersey find food, housing, utility, health and family help without asking in
public and without fighting state websites. Resources are ingested and kept
fresh by scheduled jobs, the same way `/local` events are
(`backend/local_events/`, `docs/LOCAL_EVENTS_SOURCES.md`).

## Principles (these are rules, not styling)

1. **Nothing is required.** Search and chat work with no account and no
   questions answered. The eligibility check and the saved profile are
   offered, never gated.
2. **The server learns as little as it can.** The anonymous eligibility
   check runs in the browser; the server never receives the answers. A saved
   profile is encrypted, keyed to one person, and readable by no admin
   screen.
3. **Unknown is not "no".** A resource whose eligibility we couldn't
   structure is shown as "check requirements", never hidden by a filter.
   Same rule as `late_credit()` returning `None`.
4. **Nothing on screen, in a URL, in an email subject or in browser history
   should reveal a stigmatised need** to someone looking over a shoulder, a
   shared device, or a shared inbox.
5. **Neutral language.** "Save on groceries", "Help with bills",
   "Somewhere safe to stay", never "Emergency assistance for the needy".
6. **Translation from day one** (es/zh/ko/hi, `services/i18n.py`). This
   audience needs it most.

## The journey this is designed around

> I just lost my job. I need food for my kids this week, and I want to start
> getting help with the electric bill before it's a shutoff.

1. They open `localz.sitenaut.com` (`schoolz.sitenaut.com/localz` redirects
   there; see "Routing").
2. The landing page has three things at most: a search box ("What do you
   need help with?"), three to six large category tiles, and two buttons:
   **What am I eligible for?** and **Ask privately** (the chatbot). A strip
   at the top reads "Need help right now? 211 · 988" and stays there.
3. They tap **What am I eligible for?** About 6 short screens, every one
   skippable (see "Eligibility check"). Answers stay in the browser.
4. Results: **Food today** (pantries open in the next 48 hours near their
   town, sorted by distance and hours) first, then **Programs to apply for**
   (SNAP, WIC, school meals, Summer EBT), then **Bills** (LIHEAP, USF,
   NJ SHARES, PAGE), each with a plain "Likely eligible / May be eligible /
   Check requirements" badge and a one-line reason ("Your household of 4
   is under the income limit of $X/month").
5. Each program card has **How to apply** in steps, **What to bring**
   (documents), hours, phone, and "Last confirmed <date> by <source>".
6. A quiet prompt offers **Save this for later**: on this device only (no
   account), or to an account, which also turns on alerts. The consent
   screen comes before anything is stored.

## Routing and the shell

- **Built as routes in the main app** (`frontend/src/pages/localz/`,
  `/localz`, `/localz/:category`, `/localz/r/:id`, plus `/local` as its
  Events tab), not a separate Vite app as first planned: Localz
  needs the main app's translations and `/es/` routing, chatbot, auth,
  theme and crawler prerendering, which a second app would have to
  rebuild. `LocalzLayout` adds the Help Now strip and Quick exit (button or
  Esc); `AppShell` swaps the brand and nav when `isLocalzPath()`. **No GA**:
  `initAnalytics` doesn't load gtag when the first page is Localz, and
  AppShell sends no GA hits from Localz pages. RUM collapses
  `/localz/r/<id>` to `/localz/r/:id`. Revisit a separate bundle only if
  page weight on old phones becomes the problem.
- **`localz.sitenaut.com` is Localz's own address**, served by the same web
  app: `docs/SITES_DESIGN.md`. Paths here (`/localz/food`) are the app's names
  for pages; there it is `/food`.
- **Unlike `/gradez`, `/localz/` is public and should be indexable**: people
  search "food pantry near me". The prerender/crawler branch must cover it,
  with per-category landing pages ("Food help in Cherry Hill").
  `services/prerender.py` was missing it at first, so every crawl of Localz
  was a 404. It now renders the home, provider and category pages and any
  active listing. The sitemap (`routers/seo.py`) lists the home, provider and
  category pages but no listings: every sitemap path is a render for the
  nightly warm job, and there are thousands of listings. Until they're listed,
  crawlers find only what a category page shows before "Show more" (a button,
  not a link). **A family child care listing is someone's home**,
  so its page carries `noindex` (`ResourceDetailOut.indexable`).
- **Schoolz nav:** the "Local" item becomes **Localz** and links to
  `/localz/`.
- **Localz nav:** schoolz (→ `/`, Today) · Find help (`/localz`) · Events ·
  Food · English · Housing · Health · Family · Money (each category's
  `navLabel` in `lib/localz.ts`); Legal & Safety and Everyday Needs are
  tiles on the Localz home. **Help Now** (211, 988, NJ domestic
  violence hotline, child abuse hotline) is a persistent strip, not a tab.
  Legal help, immigrant services, transportation, seniors/disability and
  veterans start as sub-sections and get promoted if usage justifies it.
- **Events** reuses `GET /local-events` with a new `help` category family
  (food distributions, mobile pantries, free tax prep days, Code Blue
  activations, coat drives). Phase 1 can simply link to `/local?category=help`.
- **Want to help?** at the foot of the home page (`VolunteerLinks.tsx`)
  links volunteer directories (Volunteer Center of South Jersey, Jersey
  Cares, Idealist, JustServe) and, while a season badge is up and its page
  lists volunteering, that page's "Volunteer & give back" heading. Links
  only: Idealist's terms forbid scraping, and NJ 211 lists almost no
  volunteer work (Inform USA `PX`), so there's no category to map. The
  Volunteer Center of South Jersey's portal (Galaxy Digital) is the one
  source worth asking for a feed.
- **Every volunteer place is also a listing.** Volunteers are what provide a
  soup kitchen's meals or a gift drive's presents, so each season-page
  volunteer place (`seasonal_attractions`, kind `volunteer`) points at the
  Localz listing for that help (`resource_id`, "What they provide" on its
  card), and the listing's "How you can help" says what volunteers do and
  where they sign up (`volunteer_url`). Where NJ 211 already lists the help,
  only "How you can help" is added; otherwise the listing is our own
  (source `localz`, below). A place nobody comes to for help (a park
  cleanup, a wreath-laying, a drive whose partner agencies pick the
  families) gets none. The migration that seeds a volunteer place records
  the choice in `_CARD_LISTINGS` or `_NO_LISTING`, and
  `tests/test_migration_0145.py` fails for a place with neither.
- **Quick exit** button on every page but the provider pages (Esc key too):
  `location.replace` to the schoolz Today page (`lib/localz.ts`,
  `QUICK_EXIT_PATH`) so Back doesn't return. Not another site: phones opened
  one in an app or a new tab, with Localz still open behind it.
  **Document titles stay generic**
  ("Localz", not "Domestic violence help").

## Data model (HSDS-aligned)

The sources that matter most already speak, or nearly speak, the Open
Referral **Human Services Data Specification (HSDS 3.0)**. NJ 211's public
search (Connect 211's platform) serves records with `serviceAtLocationId`,
Inform USA taxonomy codes (e.g. `PH-0700 Benefits Screening`), a GeoJSON
`serviceArea` polygon, `eligibilities`, `requiredDocuments`, `fees`,
`applicationProcess`, `languages`, `hours`, and `lastAssuredOn`. So model
on HSDS rather than inventing a shape, and every adapter maps into it.

**Built so far (migration 0102):** `resource_organizations` and
`resource_services`. `resource_services` flattens HSDS's service ×
location × service-at-location into one row per NJ 211 service-at-location
(their search returns exactly that unit), with `service_areas`,
`taxonomy_codes`, derived `categories` and `missing_core`. Split it into the
fuller shape below when a second source or the provider portal needs a
service at several locations. Pipeline: `backend/resources/`
(`nj211.py` adapter, `refresh.py`, `categories.py`); job
`resources.refresh`; public API `routers/resources.py`
(`GET /resources/categories`, `POST /resources/search`,
`POST /resources/types`, `POST /resources/nearby`, `POST /resources/by-ids`,
`GET /resources/{id}`).

Planned tables (Alembic, additive):

| Table | Purpose |
|---|---|
| `resource_organizations` | HSDS organization: name, alternate names, description, url. |
| `resource_services` | HSDS service: name, description, application process, fees, required documents (json list), languages, `eligibility_text` (verbatim), `category_keys`, `taxonomy_codes`, `status` (active/inactive/seasonal), `last_assured_on`. |
| `resource_locations` | Address, lat/lon (reuse `geocoded_places`), accessibility notes. |
| `resource_service_at_location` | The searchable unit: service × location, hours (structured + text), phone. Service-area-only services (a hotline, a statewide program) have no location and a `service_area` (county list or polygon). |
| `resource_eligibility` | **Structured** criteria per service, one row per criterion (below). |
| `resource_provenance` | Per record: `source`, `source_record_id`, `first_seen_at`, `last_seen_at`, `content_hash`, raw payload (jsonb). Several sources can back one service. |
| `program_rules` | Versioned thresholds for the big programs (SNAP, WIC, NJ FamilyCare tiers, LIHEAP/USF, school meals): `program`, `effective_from/to`, `table` (jsonb, household size → monthly limit, or % FPL), `source_url`, `verified_by`, `verified_at`. |
| `poverty_guidelines` | HHS FPL by year and household size, effective dates. |
| `resource_category_map` | Inform USA taxonomy code prefix → Localz category/sub-category. Data, admin-editable. |

### Eligibility criteria shape

`resource_eligibility(service_id, criterion, operator, value, confidence,
source: "structured"|"extracted"|"admin")`. Criteria vocabulary (closed,
in code like `permissions.py`, so the UI and matcher agree):

- `income_max_fpl_pct` (e.g. 185), or `income_rule` → a `program_rules` row
- `county_in`, `nj_resident`
- `household_has_child_under` (age), `household_has_pregnancy`
- `age_min` / `age_max` (of the person served)
- `household_has_member_60_plus`, `has_disability`, `veteran_or_military_family`
- `recent_job_loss`, `housing_situation_in` (renting, behind on rent,
  shutoff notice, no stable place, staying with others)
- `serves_population` (women, men, LGBTQ+ youth, survivors, …): a
  *service's* audience, matched against an optional self-description (below)
- `immigration_status_not_required` (true when a program is open to
  everyone, e.g. NJ FamilyCare's Cover All Kids, food pantries, 211)
- `insurance_status_in` (uninsured, NJ FamilyCare, …)

Matcher result per service: **likely** (every criterion known and met),
**maybe** (no known criterion failed, some unknown), **not a match** (a
known criterion failed). Not-a-match is collapsed under "Other programs
that might still help", never deleted; thresholds near the line (within
~10%) count as maybe, because the inputs are rough.

Free-text `eligibility_text` is turned into criteria by a Claude extraction
pass (same pattern as `content_extractor.py`: a tool schema, `item.get(...)`
everywhere). Anything extracted lands with `source="extracted"` and a
confidence; low-confidence rows go to an admin review queue. The verbatim
text is always shown on the card, so a wrong extraction is visible.

## Ingestion

A new package `backend/resources/`, deliberately parallel to
`backend/local_events/`: `sources/` adapters, `normalizer.py`,
`deduper.py`, `pipeline.py`, `prune.py`, one scheduled job
`resources.refresh` with params JSON, and **Test fetch** in the admin UI.
Rendering via the shared Playwright droplet like events. Same tripwires
apply and must be written into this package's notes from the start:
`prune.SOURCE_KEYS` lists every `*_sources` key; removing a source deletes
its records (here, mark inactive instead, since a vanished food pantry is
worth a human look); zero results is a WARNING, not success.

### Source types, by data shape

| Shape | Examples | Adapter | Notes |
|---|---|---|---|
| **NJ 211 search site** | `search.nj211.org` | the `nj211` params of `resources.refresh` (see "NJ 211 adapter") | **Best source by far** (~6,300 curated programs, Inform USA accredited). Scraped politely until there's usage to show them; then approach NJ 211 for a formal feed through the 211 National Data Platform, and swap this adapter for `hsds_sources`. If they say no, stop. |
| **HSDS feed / API** | NJ 211 via the NDP later; any HSDS publisher | `hsds_sources` | Same HSDS mapping as the NJ 211 adapter, so switching is a source change, not a model change. |
| **Licensed directory** | findhelp | `hsds_sources` / CSV | Paid; offers API, CSV and widgets. Fallback if 211 says no. |
| **Federal datasets** | HRSA health center sites (CSV), SAMHSA FindTreatment locator, USDA summer meal sites | `csv_sources`, `json_api_sources` | Public, structured, stable. Map to HSDS. |
| **Federal programs and their NJ recipients** | SAM.gov assistance listings (ALNs), USAspending awards and subawards | `resources.federal` (see "Federal programs adapter") | Program reference text and ids for `program_rules`; recipients become reviewer suggestions only. |
| **Child care providers** | ChildCareNJ.gov (state-regulated centers and registered family child care, with Grow NJ Kids ratings) | the `childcarenj` params of `resources.childcarenj` | **NJ 211 doesn't list individual daycares**, only the help around them (CCR&R subsidy/referral agencies, Early Head Start). See "ChildCareNJ adapter". data.nj.gov's "Licensed Child Care Centers" (`cru5-4rmm`) is from 2019: not usable. |
| **Food pantry locators** | Food Bank of South Jersey's zip locator, Plentiful directory | `listing_page_sources` / per-platform adapter | Hours change weekly; refresh daily. Check each platform's terms; prefer asking FBSJ for an export. foodbanksj.org's robots.txt refuses AI crawlers by name and AI training but allows the rest, and its firewall turns AI tools away: read it with plain code and schoolz's own User-Agent (`schoolz-localz/1.0`), never a model, and a few requests apart (the third page in a row got a 403). Its Events Calendar REST API answers that client; the Tribe adapter would need that User-Agent, since it sends a browser's. |
| **Static government pages** | DCF Family Success Centers list, county Boards of Social Services, county Code Blue pages, DCA program pages | `page_extract_sources` (render → Claude extraction to HSDS) | Low volume, high value. Store the page hash; only re-extract on change. |
| **Program rules** | SNAP/WIC/NJ FamilyCare income charts, LIHEAP/USF season dates, HHS poverty guidelines | `program_rule_watch` | **Never auto-applied.** The job hashes each source page; a change opens an admin review item ("NJ FamilyCare chart changed") and the admin enters the new table. Wrong thresholds tell people they don't qualify. |
| **Our own list** | The help behind each season-page volunteer place (soup kitchens, gift projects, Philadelphia meal programs) that NJ 211 doesn't list | migrations, source `localz` (0145) | Facts from each organization's own pages, read by plain code with `schoolz-localz/1.0` where robots.txt allows; general contacts only. No refresh job: edit through the reviewer's listing page. One-day services (Operation Turkey's Thanksgiving meals) need a look once the day has passed. |
| **Time-bound help** | Mobile pantries, food distributions, VITA tax days, Code Blue activations, toy/coat drives | existing `local_events` pipeline | Events, not resources; tagged `help`, optionally linked to a `resource_service_id`. |

### NJ 211 adapter

Investigated directly against the live site.

- **Permission check.** `robots.txt` allows `/` for all agents except
  named SEO bots, disallows `/api/` and `/admin/`, and sets
  `Crawl-delay: 10`. The search site's legal pages are a privacy policy and
  an accessibility statement only; nj211.org's policy restricts
  "photographs, artwork, and ad designs", not directory content. No
  explicit "no". **Rules this adapter keeps:** never request `/api/`;
  one request at a time, 10 s apart; an honest User-Agent naming schoolz
  with a contact URL (so they can say no to us directly); stop on any 403/429
  and raise a WARNING rather than retrying harder. Re-check robots.txt at
  the start of every run and abort if `/search` becomes disallowed.
- **Platform.** Connect 211's Next.js app. Everything is server-rendered
  into the React Server Components payload (`self.__next_f.push([1,"…"])`
  chunks); plain httpx works, no browser needed. Decode each chunk with
  `json.loads` (it's a JSON string literal; `unicode_escape` mangles UTF-8),
  then `raw_decode` the `"results":[…]` array that precedes
  `"totalResults"`. Normalise `\xa0` to spaces.
- **List pages:** `/search?query=<taxonomy code>&query_type=taxonomy`
  `&location=<label>&coords=<lon>,<lat>&page=<n>`. 25 per page,
  `totalResults` and `currentPage` in the payload. **Taxonomy codes match
  as prefixes**: `query=B` returns every Basic Needs service (BD, BH, BV,
  BM…). **Location means "serves this place", not a radius**: food pantries
  near Cherry Hill were 47 at `distance=10` and 49 at `distance=50`, and 4
  in Cape May. So crawl by *place* (one point per county or large town in
  the area), not by radius.
- **List fields:** `id` (service-at-location UUID), `serviceName`,
  `name`, `locationName`, `description` (HTML), `phone`, `website`,
  `address`, `location` (GeoJSON point), `taxonomies[{code,name}]`,
  `eligibility`, `applicationProcess`, `hours`.
- **Detail page** `/search/<id>` adds what eligibility and freshness
  need: `eligibilities`, `requiredDocuments`, `fees`, `languages`,
  `interpretationServices`, `accessibility`, `transportation`,
  `serviceAreaName` (a newline list of counties, enough without the
  polygon), `serviceArea` (GeoJSON polygon), `lastAssuredOn`,
  `phoneNumbers[]`, `organizationName/Description/Url`, `categories`,
  `alert`/`alertDate`, `originalId`. It also has `contacts`, which can name
  staff: store nothing from it except a role-level phone/email, and never
  display individuals' names.
- **Scope: all 21 counties**, one place per county (its seat), each with a
  `county` that's stored on every service its search lists
  (`listed_in_counties`). That places a service before its detail page is
  fetched, and a service listed for 10+ counties reads as statewide. County
  search ranks services that name the county, then ones listed for only a
  few counties, then statewide, then unplaced.
- **Volume and schedule.** A Cherry Hill crawl of every branch was 99 pages
  and 1,674 services (350 requests with 250 details, no refusals). All 21
  places are ~1,100 list pages, about 3 h at the crawl delay, once every
  `list_every_days`; the starting place rotates daily so an interrupted
  crawl doesn't always miss the same counties. Details are capped per run
  (`max_details_per_run`, 300), so the ~6,000-record statewide backfill
  takes a few weeks of nights. Steady state: a detail fetch only for new
  ids, ids whose listing changed, and a rolling 30-day re-check.
- **Ids that vanish** from every list crawl for two consecutive runs are
  marked inactive, not deleted.
- **A record whose own page answers 404** is not an error. NJ 211 can keep
  listing a record after taking its page down, so the list crawl never
  retires it: the first 404 is stamped (`detail_gone_since`), the page is
  asked for again each run, and after a week of 404s the listing goes
  inactive (a claimed one stays up). It comes back only when NJ 211 edits
  the record and the page reads again; a list crawl that still shows it
  unchanged leaves it retired.
- Runs as its own scheduled job (like the Mt Laurel Y), so its long,
  throttled run never holds the other sources behind it.

### ChildCareNJ adapter

**Built:** `resources/childcarenj.py`, `refresh.refresh_childcarenj`, job
`resources.childcarenj` (weekly, migration 0105). Investigated directly
against the live site.

- **Endpoint:** the search page's own JSON call,
  `GET https://www.childcarenj.gov/Services/GetProviders.aspx`. **It needs
  every parameter the page sends** (`zipcode`, `county`, `programName`,
  `camp/center/home/preschool`, `rating`, `programTypes`, `subsidised`,
  `mccynplus`, `sortKey`, `sortDirection`, `pageSize`, `currentPage`);
  with any missing it 302s to its error page. Returns
  `{"Facilities": [...], "ResultCount": n}`. `pageSize=500`; the biggest
  counties take two pages (26 requests for all 21).
- **Access:** Cloudflare 403s datacenter networks: prod on Fly is refused,
  a home connection gets 200 JSON with our honest `schoolz-localz`
  User-Agent. So the job goes direct first and, on a 403/429, sends the
  rest of the run through `/fetch-raw` on each scraper in turn (ours, the
  droplet, the Pi; `scraper_client.fetch_raw_text_from_any`), which send
  the scrapers' browser User-Agent - the owner's call. Only when every
  route is refused does the run stop. `via_scraper: true` in the job's
  params skips the direct try. The reCAPTCHA on the page is
  commented out in its own JS. There's no robots.txt (the site serves its
  "Uh Oh!" error page).
- **Volume:** 6,214 providers statewide (Oct 2026). `ResultCount` runs a
  few above what's returned (Camden 397 counted, 395 sent; no `Hidden`
  rows) - recorded as `short_counts`, not an error.
- **Types:** centers `PH-1250.1400` Child Care Centers and camps
  `PL-6400.1500-820` Summer Camps (both codes NJ 211 uses); family child
  care, which NJ 211 doesn't list, takes the parent `PH-1250` rather than a
  guessed leaf code. The Type filter matches a code exactly.
- **No coordinates** in the data: each listing is placed at its ZIP's
  center (`resources/places.py`), which for family child care is
  deliberately not the home.
- Bump `NORMALIZE_VERSION` when `fields()` changes: unchanged records are
  skipped by hash, so a normalization fix otherwise never reaches them.
- **Fields:** `UniqueProgramID`, `ProgramName`, address parts, city, zip,
  county, phone, email, website, `ProgramLicensedCapacityTotal`,
  `AgesLicensedToServe`, `ProgramFacilityType`, `LicenseType`,
  `LicenseNumber`, `QualityRating`, `LanguagesSpokenByStaff`,
  `YearlySchedule`, **opening/closing time per weekday** (structured hours,
  so the required-core rule is met), tuition per age group
  (hourly/daily/weekly/monthly), `ParticipationInLocalStateOrFederalPrograms`,
  `MealOptions`, `TrainingAndExperienceToSupportSpecialNeeds`,
  `TransportationOptions`, `SpecialSchedules` (evening, overnight,
  weekends, drop-in, emergency, rotating shifts), `DiscountsAvailable`
  (incl. sliding scale), `AdditionalDepositsAndFees`, `MCCYNPlusInd`,
  `Hidden`.
- **Codes** are decoded by a lookup object embedded in the `/Search` page
  (`programTypes`, `LicenseTypes`, `rating`, `language`, `ageGroup`,
  `FederalPrograms`, `SpecialNeeds`, `SpecialSchedules`, `Discounts`, …).
  Copy it into the adapter as a constant and re-check it monthly (a code
  that isn't in the table is a WARNING, not a silent blank). Key ones:
  facility type 1 = licensed center, 2 = registered family child care,
  3 = group care; participation 3 = **accepts state child care assistance
  (CCAP)**, the filter that matters most for Localz (335 of 394 in Camden);
  1 = Head Start; 2 = state preschool.
- **Family child care is someone's home.** The state leaves the street
  address blank for every type-2 provider (all 128 in Camden), and their
  email is often a personal address. Treat these like the portal's
  confidential addresses: show name, town, phone, hours, ages and whether
  they accept CCAP; never the email, never a map pin closer than town
  level.
- Child care maps to the eligibility vocabulary through ages served and
  CCAP; special schedules (overnight, weekends, rotating shifts) are worth
  their own filter for parents who work shifts.

### Federal programs adapter (SAM.gov assistance listings + USAspending)

Job `resources.federal`, weekly (Wednesday 5:23 ET); `resources/federal.py`
(client, normalization and `refresh_federal`, which writes only its own two
tables, so the module sits outside the Localz listing-write semgrep rules),
migration 0156.

**What these sources are, and aren't.** A SAM.gov *assistance listing*
(the old CFDA number, the ALN, e.g. `10.551` SNAP) describes a federal
program: objective, who it's for, the agency, the website. It has no NJ
places, hours or NJ income limits, so it never becomes a listing on its
own. It's useful for two things:

1. **A stable id and official text for the big programs**, for the
   "Programs to apply for" cards and the planned `program_rules` rows (SNAP,
   WIC, school meals, LIHEAP, ...). Where to apply in NJ and NJ's thresholds
   still come from NJ pages through `program_rule_watch`, never from SAM.
   Nothing shows this text to families yet; when something does, it goes
   through the translation pipeline.
2. **Finding NJ providers that 211 is missing.** USAspending files every
   grant under its ALN, so "who in NJ receives Head Start, Health Center,
   CSBG, Emergency Solutions or EFSP money" names the organizations actually
   running those programs locally. They become suggestions for a reviewer,
   never listings.

Grants.gov is out of scope: it lists funding organizations apply for, not
help families apply for (maybe a provider-portal feature later).

**The programs** are `FAMILY_ALNS` in `federal.py`, 30 of them, in code
rather than the job's params so adding one needs no change to the stored
job row. Every number and title was checked against USAspending's
assistance listing list (`POST /api/v2/autocomplete/cfda/`, no key) when it
was added; check a new one the same way.

- Food: SNAP 10.551 and its state administration 10.561, WIC 10.557, School
  Lunch 10.555, School Breakfast 10.553, Summer Food Service 10.559, Summer
  EBT 10.646, CACFP 10.558, CSFP 10.565, TEFAP 10.568 and 10.569, EFSP
  97.024.
- Bills, cash and community action: LIHEAP 93.568, Weatherization 81.042,
  TANF 93.558, CSBG 93.569.
- Kids: Head Start 93.600, CCDBG 93.575 and CCDF 93.596, home visiting
  (MIECHV) 93.870, CBCAP 93.590, early intervention (IDEA Part C) 84.181,
  21st Century Community Learning Centers 84.287.
- Health: Health Centers 93.224, Medicaid 93.778, CHIP 93.767.
- Housing: ESG 14.231, Continuum of Care 14.267, Housing Choice Vouchers
  14.871, PATH 93.150.

**Step 1: programs (SAM.gov).** `GET
https://api.sam.gov/assistance-listings/v1/search?assistanceListingId=<aln>&status=ALL`
with headers `X-Api-Key` and `Accept: application/hal+json`, one request
per ALN, so 30 a week. The owner's key allows 1,000 a day,
because their SAM login has a role on an active entity registration (10 a
day without one).

- Rows go into `federal_programs`, keyed by `aln`. The columns are `title`,
  `popular_name`, `agency`, `objective`, `beneficiary_eligibility` and
  `applicant_eligibility` (both word for word), `assistance_types`,
  `status`, `website`, `sam_program_id`, `raw`, `content_hash`,
  `fetched_at` and `last_seen_at`.
- An unchanged hash is only marked seen, the same as ChildCareNJ.
- A listing SAM marks inactive, or no longer returns (a 200 with no
  records), is marked inactive here and never deleted.
- **What SAM actually does differs from its documentation** (checked with
  the owner's key, 2026-12-03):
  - It takes the key in the `X-Api-Key` header, not only `?api_key=`.
  - It answers 406 to anything but `Accept: application/hal+json`.
  - A missing, invalid or expired key gets an empty 404, not the 401 the
    docs list.
  - The fields match the documented data dictionary.
  - A field that comes back in another shape is skipped, not a crash.

**Step 2: NJ recipients (USAspending, no key).**

- `POST https://api.usaspending.gov/api/v2/search/spending_by_award/`, once
  with `spending_level: "awards"` and once with `"subawards"`. The filters
  are `program_numbers` = `FAMILY_ALNS` less school meals, NJ place of
  performance, grant award types (02-05: no direct payments to individuals,
  and FFATA never reports a subaward to one), and the last three years.
- **School Lunch and Breakfast (10.555, 10.553) are left out of this
  search.** They pay every school food authority in the state: 14,544 of
  the roughly 15,000 NJ subgrants since October 2023. Those are schools,
  which schoolz already tracks, never a missing provider. Their programs are
  still read from SAM.
- **Three years, because subgrant reporting stalled.** NJ subgrants on
  USAspending all but stop after November 2024: 11,464 in FY2024, 3,455 in
  October and November 2024, 60 since, and none in FY2026 as of December
  2026. That is when subaward reporting moved from FSRS to SAM.gov. Stored
  rows are never deleted, so a recipient found once stays found as the
  window moves on. If subgrants start appearing again, the window can go
  back to two years.
- What's left is small. The first live run (2026-12-03, into a scratch
  database) read 1,228 grants and 232 subgrants in 16 requests, giving 186
  recipients: 143 organizations, 36 governments and 7 state agencies. The
  subgrants are mostly CACFP (child care meal sponsors), LIHEAP, ESG and
  Weatherization. The same run stored all 30 programs from SAM in 30
  requests.
- Subawards matter because the state is the prime of most formula grants
  and passes the money to local organizations (DCA's CSBG and ESG
  subgrants).
- Rows go into `federal_recipients`, one per recipient × ALN. A recipient
  is its UEI, or its name when it has none (`recipient_key`). The columns
  are `name`, `address` (the registered address), `county`, `amount`
  (summed over the window), `period_start` / `period_end`, `prime_or_sub`
  (`prime`, `sub` or `both`), `kind`, `raw` (award ids and the primes that
  passed the money on), `content_hash`, `first_seen_at` and
  `last_seen_at`.
- Aggregate rows ("MULTIPLE RECIPIENTS", redacted names) are skipped. Rows
  are never deleted: a recipient whose grant ended just stops being seen.
- A run that couldn't read both kinds completely writes nothing, so a
  partial read can't shrink the amounts.
- **`kind`** is `state` (a state agency, the prime of nearly every formula
  grant: kept, never suggested), `government` (a county, town, housing
  authority or school district, shown under their own filter) or
  `organization`. Only a name that *is* the government counts: "Tri-County
  Community Action" and "Ocean County YMCA" are organizations.
- **Matching** runs on every run, since Localz's organizations change. It
  tries the normalized name without legal suffixes ("..., INC.") against
  each organization's name and each service's organization name, then the
  street address (house number, first street word, ZIP 5) against service
  addresses. A matched recipient is already on Localz.
- **The reviewer's list** is Admin → Localz listings → "Possible missing
  providers" (`GET /admin/resources/federal-recipients`, `resources.view`).
  It shows unmatched recipients grouped by recipient, the most money first,
  with their programs, county and who passed the money on.
  - A reviewer marks one "Now listed" (after inviting them to
    `/localz/providers`) or "Not a provider families need" (`PATCH`,
    `resources.manage`).
  - The decision covers every program row of the recipient, including rows
    a later run adds. This follows the content-poisoning rule: nothing from
    this source publishes by itself.
  - A recipient's address is often an office rather than where the service
    is delivered, which is one more reason a person checks each one.

**Rules.**

- Send the honest User-Agent (`nj211.USER_AGENT`, `schoolz-localz/1.0`).
- **Zero results is a WARNING** (`resource_source_empty`), not success; a
  failed request is `resource_source_partial`.
- **An empty 404 (or a 401/403) from SAM means the key was refused**,
  almost always because it expired (personal keys last 90 days). The run
  raises `WARNING[resource_key_expired]`, which says how to renew it. It
  keeps the stored programs as they are and still refreshes recipients. An
  unset key is `resource_no_key` (recipients still run); a 429 is
  `resource_rate_limited`.
- **The key goes only in the `X-Api-Key` header, never in a URL.** A URL
  reaches OTel's HTTP spans (`url.full`; OTel redacts only AWS and Google
  signature parameters, not `api_key`), httpx's request log line and
  httpx's error messages. So `raise_for_status()` is never used, and every
  error names the path only and is raised `from None`.
- **The key is `SAM_GOV_API_KEY`**, kept in the `schoolz-local` vault (the
  local stack reads it through `env.op/secrets.local.env`) and set in prod
  as a Fly secret on `schoolz-api` from 1Password. It belongs to the owner's
  own SAM login; a SAM system account is the upgrade if that ever matters.

### Freshness and trust

- Every card shows **"Last confirmed <date> by <source>"**. Records past
  12 months unverified show a warning; past 18 months they drop out of
  eligibility results (still searchable).
- **Dedup** across sources on normalized org name + address + phone; the
  higher-trust source wins per field (211 > government page > pantry
  directory > extraction).
- **A changed phone number or URL on an existing record goes to review**
  before it's published (see "Content poisoning").
- A **"Something wrong?"** link on every card feeds the existing
  `community_submissions` review queue.

## Summer camps

`campz.sitenaut.com` (`/localz/camps` inside the app, `docs/SITES_DESIGN.md`):
summer camps in Camden, Burlington and Gloucester counties, with what parents
compare them by. Owner decisions: they have their own site, every researched program is published with the
unconfirmed ones labelled, last summer's details show labelled until a camp
posts the next, and signed-in people can ask for a reminder.

- **A camp is an ordinary listing** (taxonomy `PL-6400.1500-820` Summer
  Camps, category `kids-family`), so search, the chatbot, the reviewer pages
  and the provider portal (a camp claims and corrects its listing) need
  nothing new. `camp_details` (migration 0160) adds one row per listing:
  subjects (`resources/camps.SUBJECTS`), ages and grades as numbers, the
  season the details are from, dates, price, registration link and opening
  date, what the camp says about next summer, and `confirmed` (read on the
  camp's own pages, rather than a directory or search results).
- **The list is our own** (`backend/resources/summer_camps.json`), researched
  per county and subject by headless Claude workers in December 2026 and
  then rewritten for parents (one town, numbers, a one-line summary, no
  research remarks). Nothing in the app fetches a camp's page. The weekly
  `resources.camps` job loads the file: every program is a `source="camps"`
  listing, written through `ownership.apply_source_fields`.
  The file is the whole list, so a program that leaves it is retired. An
  unchanged program is skipped by hash (bump `camps.NORMALIZE_VERSION` when
  the mapping changes). **Take a camp down with Hide, not Delete**: a deleted
  listing comes back on the next load.
- **One camp, one listing.** A record's `merges` names every other listing of
  the same camp as `<source>:<source_record_id>`: ChildCareNJ's or NJ 211's,
  or one of ours under a key that left the list. Those get status `merged`
  and `merged_into_id` (migration 0164): off every public surface, left alone
  by their source's refresh, and their page opens the camp's. The camp's page
  quotes the state's record (licensed, takes child care assistance) with its
  link. Take a name out of `merges` and that listing comes back. A listing a
  provider keeps, or a reviewer hid, is never merged.
  - Only `merges` merges. Matching by name put four camps' details on another
    program's listing (a YMCA has several camps at one address), so a look-alike
    is only reported, in the run's `possible_duplicates`.
  - **A new research export must carry `merges` over**, or the duplicates
    come back. Researching by county finds the same camp several times.
- **Freshness:** most camps post next summer between January and March. The
  list is updated by researching again and shipping a new file; until then
  each card says which summer its details are from (`season_year`), and the
  page's "Summer <year> posted" filter shows the ones already updated.
- **`POST /camps/search`** returns every camp around a place at once (a few
  hundred), and the phone filters by subject and age and sorts closest
  first: the server hears a county and a grid-snapped box, as with
  `/resources/nearby`. With no place set it returns the three covered
  counties.
- **Reminders** (`camp_reminders`, `/camps/reminders`): one row per account
  and camp, refused to API keys, deleted with the account, at most 50. The
  daily `resources.camp_reminders` job emails the account address the day
  before registration opens (until a week after) and when the camp posts a
  newer summer than the one shown when the reminder was set: one email per
  person per run, naming the camps. Naming them is fine here (a summer camp
  isn't a need anyone hides), unlike the generic alerts planned for
  help listings under "Alerts". `/privacy` lists them.
- **What is counted** (the `visits` skill's report shows all three): visits
  to the camps page; camp listings opened, as one `page_visits` row for all
  of them (`/localz/r/:camp`), which the listing page sends in place of
  `/localz/r/:id` once the listing has loaded and says it is a camp (`is_camp`
  on `GET /resources/{id}`: the camps page's own rule, so another source's
  camp with no details counts too); and
  how many reminders each camp has (`GET /camps/reminder-counts`,
  `analytics.view`), never whose. Which camp someone opened, and what they
  filtered by, are not counted. `/privacy` says all of this.

## Provider portal

Pantries, shelters, clinics and other programs can add and maintain their
own listings at `/localz/providers` ("List your program"). The scrapers
give breadth; the portal gives accuracy on what changes weekly (hours,
closures, what's in stock), which no scraped source keeps current.

### What's built (v1)

Migration 0107; rules in `backend/resources/portal.py` and
`resources/ownership.py`; routers `routers/provider_portal.py`
(`/provider-portal/*`) and `routers/admin_resources.py`
(`/admin/resources/*`); pages `frontend/src/pages/localz/providers/`,
`pages/LocalzReview*Page.tsx` and `pages/LocalzListingAdminPage.tsx`; tests
`backend/tests/test_provider_portal.py`.

- **Tables:** `resource_onboarding_requests` (the form as JSON, the private
  address encrypted beside it, contact person, checklist, decision),
  `provider_memberships` (**one row per user and listing**, not per
  organization: NJ 211 organizations are matched by name, so one name can
  cover unrelated services), `resource_change_requests` (held edits and
  scraper conflicts), `resource_change_log` (before/after, one-step revert),
  `resource_private_addresses` (encrypted, its own table so no
  `select(ResourceService)` ever carries it). New `resource_services`
  columns: `address_kind`, structured `hours`, `week_hours`, closure dates
  and note, `cost_kind`, `provider_owned_fields`.
- **Provider-entered listings** are `source="provider"`, so no scraper's
  per-source missing-marking touches them. A **claimed** scraped record
  keeps its source; `provider_owned_fields` names what the provider set, the
  refresh skips those and files one `source_conflict` change request per
  disagreement, and a claimed record is never marked inactive when the
  source drops it.
- **"Ask to be listed"**: no account, bot check, and at most 3 an hour / 6 a
  day per connection, counted by a salted one-way hash of the IP stored on
  the request (never the address itself).
- **Self-serve form** with the required core, "Is this you?" match and
  claim, completeness meter (`completeness()` in Python and
  `lib/providerPortal.ts`, kept in step by a test on each side), draft,
  submit, edit while changes are requested, withdraw. Bot check on creating
  a request; 5 new requests a day and 10 open per account.
- **"Tick every one that's yours"** (`Submission.claims`, no migration: the
  ids ride in the form JSON). An agency with many programs is usually
  listed already, several times over, so a new request opens on one
  question (the organization's name), shows every listing under that name
  with a checkbox, and asks only "do you run a program that isn't on this
  list?". Ticked listings are **linked as they stand** on approval
  (`onboarding.link`): nothing typed replaces them, no field becomes
  provider-owned, and the member corrects each afterwards with quick
  updates. With nothing to add, the organization's name is the whole
  required core; `services` then holds only programs we don't list. A
  ticked listing that has gone hidden or inactive by approval is skipped,
  never revived. Reviewer flags: listed under a different organization
  name (the match is by similar name), already managed by someone else, no
  longer active. The call can be skipped only when *every* ticked listing
  published an email and no new program rides along; one code then
  confirms every membership of that request sharing the address. The older
  single `claimed_service_id` (the form's values take the listing over)
  still works for requests made that way and for a reviewer's merge.
- **"How will you keep your listings current?"** (`Submission.upkeep`): an
  organization that already keeps its own website right shouldn't have to
  keep a second place. Three answers: update it here (the default), read
  our website (the pages to read), or our feed or API (its address or
  docs). The last two are **a request to us, not a switch**: the reviewer
  gets an `upkeep_website` / `upkeep_feed` flag with the addresses, the
  listings are approved as usual, and nothing reads the site until someone
  sets a source up for it. Not built: storing the answer on the listing
  after approval, and any per-organization reader. The form and
  `/localz/providers` also say that a listing nobody has confirmed in a
  long while is marked out of date and then taken down - **policy stated,
  not yet enforced**: today a listing only shows when it was last
  confirmed (see "Freshness and trust" for the planned thresholds).
- **Review queue** `/admin/resources/onboarding` (tab "Localz" with a badge
  counting new requests plus held edits): duplicates (name, phone, street,
  every source), flags (email vs website domain, free email, a phone listed
  for another organization, short or payment links, a fee on a normally
  free kind of help, confidential address, already managed), the five-item
  checklist, approve, merge, request changes (note required), reject
  (reason + note), edit before approving, held edits, history with revert,
  members (add by account email, verify). An admin-assisted request needs a
  second reviewer whenever more than one person holds `resources.manage`.
- **Quick updates** (`/localz/providers/listings/:id`): Closed today,
  temporary closure, this week's hours, regular hours, alert, description,
  languages, documents and eligibility note publish at once for a verified
  member; name, organization, address, phone, website, email, free -> fee and
  a new kind of help are held. Everything from an unverified member is held.
  Public cards and pages show the closure, the alert, this week's hours, and
  "Location shared after you call" for a confidential listing.
- **Account deletion** removes the person's memberships, every request that
  never became a listing and their pending edits; approved requests forget
  who asked; log rows stay unattributed.
- **Kinds of help** offered in the form are a fixed list mapped to Inform
  USA codes (`resources/provider_types.py`), so a provider listing lands
  under the same category as a scraped one.
- **Programs with their own details** (migration 0109), for a neighborhood
  center whose ESL class, monthly pantry and sewing group each run
  differently. Each program in a request may set its own hours, who can
  come, cost and place (null = "same as the organization's"), plus in
  person / online / both (`delivery`) and how it takes people (`signup`:
  drop in, open, waiting list, closed until a date). The core is met by the
  organization's answer or by every program's own. A program's own place is
  always public and is ignored for a confidential organization; an
  online-only program gets no address and lists in the organization's
  county. Sign-up and delivery are quick updates.
- **Schedules beyond weekly**: "Nth weekday of the month" (`monthly`, weeks
  1-5 or last), every other week (`alternate_weeks_from`), and a yearly
  season (`season`, "MM-DD" to "MM-DD", may wrap the new year). Cards and
  pages show the next two dates (`next_open`) only when a plain weekday list
  can't say it: monthly, every other week, or out of season.
- **Post a date** (migration 0110): a verified member posts a one-time
  event for a listing (a screening day, a meeting, a mobile pantry stop),
  at the listing's place or another public one. It is a `local_events` row
  (`source="localz"`, `resource_service_id`, tagged `community-help`), so it
  lists on `/local` and under "Coming up" on the listing. It publishes at
  once, so unverified members can't post, and a confidential listing never
  can (an event's place would give the location away). A reviewer takes one
  down with the log's revert; at most 30 upcoming per listing.
- **Email** (migration 0111, `services/mailer.py`, `resources/portal_mail.py`):
  Gmail SMTP (docs/ENV_SETUP.md), an encrypted outbox sent right after the
  request and retried by the hourly `email.outbox` job; a message's address
  and body are erased once sent. Decision emails for requests and held
  edits go to the requester's account email. **Verify by email**: a claim of
  a listing whose *source* published an email (NJ 211) can be approved
  without the call; the member starts unverified (everything held) and
  confirms with a 6-digit code sent to that address - never to one the
  requester typed (15 minutes, 5 tries, 3 codes an hour, only the hash
  kept). **"Is this still right?"**: the weekly `resources.provider_checkin`
  job emails members of listings not confirmed in 90 days (at most every
  30); "Yes, it's all still right" or any published quick update moves
  `last_assured_on`. Provider-facing and English; people looking for help
  are never emailed (alerts are still deferred).
- **How you can help** (`ways_to_help`): volunteer roles, a volunteer
  sign-up link, things to donate and a wish-list link, shown last on the
  listing. No money link on purpose. Roles and items publish at once; a new
  sign-up or wish-list link is held for review and gets a reviewer flag;
  short and payment links are refused.

### Deferred, and why

- **SMS codes and invite links.** Email is built (below); a brand-new
  listing is still verified by a reviewer calling its number, since every
  address on it was typed by the requester.
- **Owner-invites-editor**: a reviewer adds a member by account email
  instead (unverified until called).
- **Geocoding and the map confirm**, and the "address outside the service
  area" flag: provider listings are placed at their ZIP's center.
- The 3-business-day Grafana alert and weekly review counts.
- **Reverting a private address change**: the log never holds the address,
  so a revert restores public columns only.

### Required core (a listing can't be submitted without it)

| Field | Rule |
|---|---|
| **Organization name** | Required. Matched against existing records ("Is this you?") before a new one is created. |
| **Program/service name** and **what you provide** | At least one service, each with a category picked from the Localz list (mapped to an Inform USA code; free text alone isn't accepted) and a one-line description. |
| **Address** | Required, geocoded and confirmed on a map. Three kinds: **public** (shown); **confidential** (collected and verified, **never published, never sent to the chatbot or search index**: domestic violence shelters, safe houses, youth shelters; the public listing shows a phone/hotline and "Location shared after you call"); **service area only** (mobile pantries, home delivery, hotlines: counties/towns served, plus a mailing address for verification). |
| **Hours** | Structured weekly schedule (day + open/close, several ranges per day, optionally every other week), certain weeks of the month ("3rd Wednesday"), or one explicit choice: 24/7, by appointment, call for hours. "Call for hours" also requires a phone. A yearly season is optional. Free text is a note *on top of* the schedule, never instead of it. Each program may set its own. |
| **Phone** | Required: one public number people can call. |
| **Who can come** | Required, but with a one-tap "Open to anyone" option. Otherwise structured choices from the eligibility vocabulary (counties/towns, ages, income, families with children, …) plus a text note. |
| **Cost** | Required: free / sliding scale / fee (with amount). |

Strongly prompted but optional: what to bring (documents), languages
spoken, accessibility, website, email, walk-in vs. appointment, how to
apply. A completeness meter shows what's missing.

**The same rule applies to scraped data.** A record missing a core field
(NJ 211 records sometimes have no hours or only "call") is stored and
searchable but marked incomplete: it isn't shown as "Likely eligible", and
it goes on an outreach list ("invite this provider to claim their
listing").

### Accounts, claiming and verification

- A provider signs in with an ordinary schoolz account (Supabase on
  prod), then creates or **claims** an organization.
  `provider_memberships(user_id, organization_id, role: owner|editor,
  verified_at, verified_by)`; an owner can invite editors (volunteers
  rotate).
- **Verification before anything publishes**, in increasing strength:
  the account's email domain matches the organization's website domain;
  a code sent to the organization's listed phone (SMS or voice) or email
  as already known from NJ 211; or an admin calls the listed number. A
  church pantry with a Gmail address and no website gets the phone call.
- **Claiming a scraped record** links the membership to the existing
  `resource_services` row. From then on, provider-entered fields win over
  scraped ones (`resource_provenance` records which source set each field).
  If NJ 211 later changes a field the provider set, that's flagged for
  review, not silently applied either way.
- New reviewer permissions in `permissions.py`: `resources.view` /
  `resources.manage` (the review queue, verification, merges), held by the
  **Localz reviewer** role. Granting a provider membership is
  `resources.manage`, not super admin.

### Onboarding approval (admins approve every new resource)

No new organization, and no claim of an existing one, goes live without an
admin approving it. Verification proves the person controls the contact
details; approval is a human deciding the resource is real, legitimate and
belongs in Localz.

**Ways a resource asks to be onboarded**, all landing in the same queue:
- **Self-serve:** the provider fills in the portal form and submits.
- **"Ask to be listed"** on `/localz/providers` and the Contact page: a
  short no-account form (organization, contact person, phone, email,
  what you provide, town). It creates a `submitted` request with
  `origin="inquiry"`; an admin either invites the provider to finish it in
  the portal or completes it with them by phone.
- **Admin-assisted:** when a pantry emails or calls, an admin starts the
  request on their behalf (`origin="admin_assisted"`), fills what they
  know, and sends an invite link so the provider can review, complete and
  own the listing. The request still goes through the same approval, by a
  second admin where there's more than one.

**States** (`resource_onboarding_requests.status`):
`draft` → `submitted` → `in_review` → `approved` | `changes_requested` |
`rejected`, plus `withdrawn` by the provider. `changes_requested` returns
to `submitted` when the provider resubmits. Only `approved` creates or
links the `resource_services` rows and the `provider_memberships` row;
before that the submission lives only in the request (a draft, never
public, same as `CommunitySubmissionItem`).

**Review queue** at `/admin/resources/onboarding` (permission
`resources.manage`; viewing `resources.view`), oldest first, with a badge
in `AdminLayout`. Each request shows the submission, the completeness of
the required core, likely duplicates (name/address/phone match against
existing records, including NJ 211), the verification result, and
automated flags: domain mismatch, a phone that matches a different
organization, link shorteners or payment links, a fee on a category that's
normally free, an address outside the service area.

**Reviewer checklist** (each item ticked and recorded before Approve is
enabled):
1. The organization exists: website, NJ 211 listing, IRS nonprofit lookup,
   a church/municipal listing, or a call.
2. The submitter is connected to it (verification passed, or the admin
   confirmed by calling the listed number).
3. Required core is complete and plausible (hours make sense, address
   geocodes to the right place, categories fit the description).
4. Not a duplicate; if it is, **merge** into the existing record instead
   of creating a new one.
5. Confidential-address listings: the address is marked confidential and
   the public view shows no location.

**Admin actions:** Approve · Request changes (a required note, emailed to
the provider, with the fields to fix highlighted in their form) · Reject
(a reason from a short list plus a note; the provider is told politely
and can contact us) · Merge into an existing record · Edit before
approving (logged as the admin's change). Every decision is written to
`resource_change_log` with the reviewer and the checklist answers.

**Provider side:** the portal shows where the request stands ("Submitted
— we usually review within 3 business days"), emails on every decision,
and lets them edit while it's `changes_requested`. While waiting they can
still see and edit their draft; nothing is public.

**Targets:** a request waiting more than 3 business days shows in the
admin overview and pages through the same Grafana path as other
operational alerts. Reviews are counted in the analytics table
(submitted / approved / rejected per week) so the backlog is visible.

### What publishes immediately vs. what waits for review

Mirrors the content-poisoning guard: people in need are targeted by
scammers, and a hijacked provider account is the easiest way in.

- **Immediately (verified providers):** hours, temporary closures
  ("closed today", "closed for the holiday"), service alerts ("out of
  produce this week"), description, languages, documents, eligibility
  note.
- **Held for review** (same admin queue, as a change request rather than
  an onboarding request): organization name, address, phone, website,
  email, cost changing from free to a fee, adding a category, and every
  change from an unverified account. New organizations always go through
  onboarding approval above. The old
  value stays live until approved.
- Every change is kept in `resource_change_log` (who, when, before, after)
  so a bad edit can be reverted in one step.

### Reviewer control of live listings

Admin → Localz → **Live listings** lists every listing a provider looks
after (submitted through the portal, or a scraped one someone manages),
least recently confirmed first, so a program that closed without telling
anyone rises to the top. Plain NJ 211 / ChildCareNJ rows are their
sources' to keep and aren't listed.

- **Edit**: the provider's own quick-update form, but nothing is held: a
  reviewer's edit publishes at once, logged as `reviewer.update` and
  revertible.
- **Hide** (`status = "hidden"`, a reason required): off search, its page,
  eligibility results and its dates on `/local` at once. Its provider can't
  edit or confirm it, so a taken-over account can't keep changing it. No
  refresh reactivates a hidden row (`refresh.py` skips it; "inactive" is
  the source's word, "hidden" is the reviewer's). Unhide puts it back.
- **Delete**: only `source = "provider"`. A scraped row would return with
  the next crawl, so it can only be hidden. Memberships, held edits, the
  private address and posted dates go with it (ON DELETE CASCADE); a
  `listing.delete` log entry keeps its id and name.

### Keeping it fresh

- **"Is this still right?"** emails every 90 days with a one-click
  "Yes, still accurate" (sets `last_assured_on`) and an edit link. No
  answer for 180 days → "Not recently confirmed" on the listing; 365 →
  dropped from eligibility results until confirmed.
- **Quick updates** are the main screen of the portal, not buried in a
  form: "Closed today", "Change this week's hours", "Post a distribution"
  (creates a `help` `LocalEvent` tied to the service: mobile pantries,
  turkey giveaways, coat drives).

### Portal safeguards

- `BotCheck` and per-account/per-IP limits on create, like
  `community_submissions`.
- Staff names and personal contact details are collected only for
  verification and never shown publicly. A listing's public contact is a
  role ("Pantry coordinator"), not a person.
- Confidential addresses are encrypted at rest (`EncryptedText`) and
  excluded from every public schema, the chatbot's tools, exports, and
  the search tallies. A test asserts no public endpoint returns one.
- Links are checked against the organization's known domain; shorteners
  and payment links are refused.

## Eligibility check (anonymous)

### What's built (v1): "What am I eligible for?"

A simpler first cut of the flow below, shipped as one sheet rather than
seven screens, because it works as a filter on the lists people are already
browsing:

- **Criteria** live in `resource_eligibility` (migration 0104), one row per
  *distinct* eligibility sentence keyed on its normalized text
  (`resources/eligibility.py:text_key`), not per service and not the
  per-criterion table sketched above: ~1,500 sentences cover ~2,200
  listings, and "Open to the public" is one row. Stock phrases are
  recognized in code; the rest are read by Haiku in batches of 25 at the end
  of each `resources.refresh` run (`max_eligibility_per_run`, scheduler
  Anthropic key). Bump `VERSION` to re-read everything after a prompt change.
  Vocabulary: ages of the person served, ages of a child for family
  programs, `requires` (veteran/military, disability, pregnancy or new baby,
  uninsured, job loss, families with children, low income, homeless),
  `focus` (women, men, LGBTQ+, survivors), `either` (any one group is
  enough), `asks_immigration_status`, and `other` (a referral, a diagnosis).
- **The API** returns each listing's criteria on search and detail
  (`eligibility`, null until read). Answers never go to the server
  unless a signed-in person saves them to their account ("Saved profile").
- **The sheet** (`pages/localz/FitButton.tsx`, questions in
  `FitQuestions.tsx`, matching in `lib/localzFit.ts`): household ages as
  bands, five "does this apply" chips, "services that focus on…",
  "programs that don't ask about immigration status first", and "Remember
  on this device" (off = session storage; Quick exit clears both). **No income question yet**: listings
  rarely state a number, so asking would collect a sensitive answer that
  improves nothing until `program_rules` exist.
- **Labels**: *For you* (a check mark; everything it asks is something you
  said), *Open to everyone*, *Check if you qualify* (income, a referral, or
  anything we can't tell), and for a mismatch no pill at all - just "For:
  ages 60 and up", sorted under "Other programs that might still help".
  Never red, never "not eligible". Focus only ever adds a match. With
  `either`, the right age alone only reaches "check" (the model reads
  "adults with disabilities" as either/or often enough to matter).
- Sorting covers the listings loaded so far; the server's order is kept
  within each label.

Runs entirely in the browser. The flow fetches the rules it needs
(`GET /resources/rules?county=camden`: program rules, poverty guidelines,
and the structured criteria for services in that county, a few hundred KB
gzipped, cacheable, identical for everyone) and evaluates locally.
**The answers never leave the device.** The search API takes only the
non-sensitive parts (category, county or rounded location, text query) and
returns services with their criteria; the browser tags and sorts them.

Screens (each skippable, "Prefer not to say" everywhere, a progress bar,
plain words, no red):

1. **Where** — town or ZIP (picker reuses the schoolz town list). Rounded
   to two decimals like `eventsNear.ts`.
2. **What's going on?** — chips, choose any: Lost a job or hours · Behind
   on rent or mortgage · Shutoff notice · Need food this week · New baby or
   expecting · Need health coverage · Need child care · Not safe at home ·
   Somewhere to stay tonight. ("Not safe at home" and "Somewhere to stay
   tonight" short-circuit to Help Now first, then continue.)
3. **Who do you live with or share money with?** — a count, then ages as
   bands (under 1, 1–4, 5–12, 13–17, 18–59, 60+). Phrased this way on
   purpose: no "head of household", no assumption about who's a parent.
   Covers grandparents raising grandkids, kinship and foster care, adult
   children, roommates, and kids who split time between two homes ("count
   them if they stay with you at least half the time").
4. **Money coming in** — monthly or yearly, a range picker, not an exact
   figure. "Before taxes. Include unemployment and child support. A guess
   is fine." Then: "Has it dropped recently?"
5. **A few things some programs ask about** (all optional): someone
   pregnant · someone 60+ · someone with a disability · veteran or military
   family · health insurance now.
6. **Programs open to everyone** — *not* an immigration question. Wording:
   "Some programs ask about immigration status and many don't. Want to see
   the ones that don't ask first?" A toggle, not a status. **We never ask
   for or store anyone's status.**
7. **Anything else that would help?** (optional) — language; "Show
   services that focus on…" with multi-select including LGBTQ+-affirming,
   women, men, people of any gender, survivors of violence, youth, seniors,
   specific cultural communities, and a free-text "something else".

### On identity, gender and culture

- **Gender is never asked as a demographic.** It's only relevant to which
  shelters or programs serve whom, so it's asked as "services that focus
  on…" (above), with "people of any gender" and self-description options.
  No "sex assigned at birth" question anywhere. No binary assumptions in
  household questions ("people", "adults", "kids", never "mother/father").
- **Sexual orientation, race and ethnicity are never asked.** No program in
  scope determines eligibility by them. People looking for LGBTQ+-affirming
  or culturally specific services get those as **filters**, which a person
  chooses, not demographics we hold.
- **Pronouns** are an optional field on the saved profile, used only to
  address them in emails. Never required, never inferred.
- **Services tagged as affirming** come from source data (Inform USA has
  target-population codes) or admin review, never inferred by the model.
- Copy reviewed by a community partner (a Family Success Center, a 211
  call specialist, an LGBTQ+ youth org) before launch. Spanish copy written
  in the established *usted* register, reviewed by a native speaker, not
  only machine-translated.

## Saved profile ("My services profile")

### What's built (v1)

- **Device tier** (`lib/localzFit.ts`): session answers under `sz_s1`,
  "Remember on this device" under `sz_d1` as `{a: answers, t: saved-at}`,
  dropped on read once 90 days old (or dated in the future, or unreadable).
  The old `localz_fit` key is migrated once and removed. **Quick exit
  clears the device save too**, not only session storage: someone leaving
  in a hurry is better served by losing their answers than by leaving them
  behind. "Forget this device" sits under the switch in the sheet and on
  the account page.
- **Account tier**: `consent_records` and `services_profiles` (migration
  0106). The profile column is `EncryptedText(purpose="services_profile",
  required=True)`: Fernet keys derived per purpose from every
  `DATA_ENCRYPTION_KEYS` key (so rotation works as for Gmail tokens, and the
  plain key can't open it), and never stored or read as plaintext. **With
  no key configured nothing is saved** (`PUT` answers 503
  `encryption_unavailable`, the UI hides the option): set a local key to
  try it locally.
- **API** `/me/saved-answers` (`routers/saved_profile.py`), a neutral path
  because paths reach the request log: `GET` (reading is using:
  `last_used_at`), `PUT`, `DELETE`, `POST /consent`, `DELETE /consent`.
  Owner only by construction (every query is the caller's own id, nothing
  takes a user id), **API keys refused outright**, no permission key, no
  admin count. Saving needs a current `services_profile` consent (409
  `consent_required`); a grant must quote the current `POLICY_VERSION`
  (`resources/saved_profile.py`, 409 `policy_changed`). A stale grant
  withholds the answers until consent is given again. Delete and
  withdrawal both hard-delete the profile and withdraw every services
  consent (the consent row keeps `withdrawn_at` as the record). Account
  deletion removes both tables' rows, and both cascade on `users`.
- **Validation**: exactly the sheet's vocabulary (ages, `has`, `focus`,
  `noStatusFirst`), unknown keys and repeats refused, 1 KB cap; a frontend
  test reads the Python tuples so the two can't drift. Saving nothing
  deletes the profile.
- **UI**: in the sheet, signed in, "Use my saved answers" and a "Save to my
  account" switch (fetches the profile only when the sheet opens); the
  consent screen (`SavedProfileConsent.tsx`, unticked, its own step);
  Account → My services profile (`/account/saved-answers`): the answers in
  plain words, edit (the same questions), one-tap delete with a confirm,
  consent status and date.
- **Tests** (`tests/test_saved_profile.py`): owner only (anonymous, another
  user, a super admin and an all-permission API key), consent and policy
  bumps, hard delete, ciphertext at rest, validation, no profile value in
  any captured log record, and no statement touching `students`,
  `guardian_student_links` or `notifications` while a co-parent of the
  same child sees nothing.

**Deferred**, and why:

- **Alerts** (not built; outbound email exists since migration 0111, used
  only for providers): `alerts_enabled`/`alert_frequency`
  exist and default off, the `services_alerts` and `services_alerts_named`
  purposes are defined but can't be granted (400), no job, no toggles.
- **Inactivity expiry**: only `last_used_at` is kept. The 12-month email
  and 30-day delete come with the alerts job.
  The consent screen promises "until you delete it", so adding expiry is a
  `POLICY_VERSION` bump.
- **"Your saved info was updated" email** and a short session for the
  profile page (breach row 2): need email / session work.
- **Pronouns**: not collected; nothing uses them until alerts email.
- `/privacy` and the account pages aren't translated yet (English-only
  pages); the new strings in the Localz sheet and the account section are.

Two tiers, so "save it" doesn't have to mean "give us your data":

1. **On this device** (no account): stored in `localStorage` under a
   neutral key, auto-expires after 90 days, a visible "Forget this
   device" button. Lost if the browser is cleared, and that's acceptable.
2. **In my account** (schoolz account or a new one): enables re-running
   anywhere and email alerts. Account → **My services profile** section in
   `frontend/src/pages/account/` (next to Family, Notifications, Privacy).

### Consent

- A dedicated consent screen before the first account save, separate from
  signing up for schoolz, in plain language: what's saved, why (matching
  and alerts only), who can see it (only you; not other guardians, not
  schools, not admins), where it's processed, how long it's kept, how to
  delete it (one tap, immediate). Checkbox unticked by default.
- `consent_records(user_id, purpose, policy_version, granted_at,
  withdrawn_at)`: purposes `services_profile` and `services_alerts`
  separately. Changing what's collected bumps `policy_version` and asks
  again.
- Withdrawal deletes the profile immediately (hard delete), not a flag.
- `/privacy` gets a Localz section, and the New Jersey Data Privacy Act's
  "sensitive data" categories (financial information, health, status as
  transgender or non-binary, citizenship/immigration) apply in spirit even
  if schoolz is under its thresholds: opt-in consent, purpose limitation,
  and a written data protection assessment before launch.

### Storage

- `services_profiles(user_id PK, profile EncryptedText, updated_at,
  last_used_at, alerts_enabled, alert_frequency)`. The whole profile is
  **one encrypted JSON blob** using `crypto.py` with its own derived key
  (`derived_key("services_profile")`), so a dump, a pooler leak, or a
  `SELECT *` yields nothing usable, and nothing in it is queryable in SQL
  on purpose.
- **Keyed on `user_id`, never on a `Student` or a household.** A `Student`
  is shared by every linked guardian (CLAUDE.md, "per-account vs
  per-student keying"). A co-parent, including an abusive one, must never
  see or infer another guardian's services profile, matches, or alerts.
  Nothing from it appears in any shared view, `Notification`,
  `guardian_matched` flow, or the chatbot's personal tools for another
  user.
- Inactivity: 12 months without use → email asking to keep it; no answer
  in 30 days → deleted. (Not built: comes with the alerts job; see
  "What's built".)
- **Backups:** the nightly `pg_dump` (docs/BACKUPS.md) contains the
  encrypted blob. It's still unreadable without `DATA_ENCRYPTION_KEYS`,
  but a deleted profile persists in old backups until they rotate out,
  and `/privacy` must say so with the retention period.

### Alerts

Not built yet; the columns and consent purposes exist, off.

- A scheduled job (`resources.alerts`) decrypts each opted-in profile in
  memory, runs the same matcher against services first seen since the last
  run, and sends a digest (weekly by default, daily optional).
- **Outbound email exists now** (Gmail SMTP, `services/mailer.py`, migration
  0111, provider emails only; Supabase sends auth mail). Alerts would use it,
  with open/click tracking **off**.
- **Email content is deliberately generic**: subject "New on schoolz this
  week", sender "schoolz". The body says "There are 3 new programs that
  may fit your saved profile — sign in to see them" and lists no program
  names. A shared inbox or a lock-screen preview reveals nothing. People
  can opt in to have program names included (a separate consent purpose,
  `services_alerts_named`, off by default); the subject stays generic
  either way.

## Search analytics (anonymous)

Goal: know what people need (which categories, which filters, what words
they type, which counties) without being able to tie any of it to a person
or reconstruct one person's session.

- **New table `resource_search_tallies(day, dimension, value, county,
  count)`**, upserted the way `page_visits` is: an allowlist of
  dimensions (`category`, `filter:<key>`, `query_term`, `eligibility_run`,
  `result_click_category`, `zero_results_category`), no user id, no
  session id, no IP, no timestamp finer than a day, county never ZIP.
- **Marginals, not combinations.** Each filter is counted on its own.
  "Camden County + pregnant + under 130% FPL + LGBTQ+-affirming" stored
  together is a fingerprint; stored as four separate counts it isn't.
  Eligibility-check answers themselves are **never** sent (they never
  leave the browser); only "an eligibility check was completed in
  <county>" is counted.
- **Free-text queries are scrubbed before storage**: drop anything with
  an email, a phone number, a run of 3+ digits, a street-address pattern,
  or a capitalized name pair; lowercase; strip to known words. Then a
  **k-threshold**: a term is only shown in dashboards once it has appeared
  ≥5 times in a week; rarer terms count toward their mapped category
  (keyword → taxonomy map) and the text is discarded at the weekly rollup.
- **Zero-result searches** are the most useful signal (the gaps in what we
  offer): tally them by mapped category.
- Searches go in **POST bodies**, never URL query strings, so they never
  reach nginx/Fly access logs, Faro RUM, browser history, or a shared
  link. (Same reasoning as `POST /local-events/place`.) Category pages can
  have URLs; free text can't.
- Rate-limited per IP in memory (not stored) so a script can't pollute the
  tallies.
- Grafana panel off this table; no GA in Localz at all.

## Chatbot

- `search_resources(query, category, county)` is live on the public MCP
  server, so the chatbot uses it for every caller. Still to come:
  `get_resource(id)`, and an eligibility explainer that applies
  `program_rules` to numbers the user gives *in the conversation*. Nothing
  from chat writes to the profile.
- `_log_tool_call` logs only the category and county of a Localz search,
  never the free text (it's where people write "my husband hits me").
- A shelter-looking listing's address stays out of chat answers even when NJ
  211 published it (`_HIDDEN_SHELTER_RE`, `mcp_server.py`).
- Chat goes to Anthropic; the chat panel says chats go to "our AI provider"
  and `/privacy` names Anthropic. Check that the account's data
  retention terms are acceptable for this content before launch; signed-in
  Localz chats should use the same provider setting as signed-in schoolz
  chats (children's data), not the anonymous one.
- The chatbot's prompt must route crisis disclosures to Help Now (988,
  211, DV hotline) before anything else, and must not ask follow-up
  questions about immigration status.

## Where breaches could happen, and the guard for each

| # | Surface | What could leak | Guard |
|---|---|---|---|
| 1 | **Database dump, backup, or pooler credential leak** | Saved profiles | Field-level encryption with a purpose-derived key held outside the DB (`crypto.py`); `ENCRYPTION_REQUIRE=1` before launch; backups are already age-encrypted; profile is one opaque blob, not columns. |
| 2 | **Account takeover** (reused password, phished Google account) | One person's profile and matches | Supabase auth; encourage the optional authenticator app for accounts with a saved profile; email on profile change ("Your saved info was updated"); short session for the profile page; no export of the raw profile except to the signed-in owner. |
| 3 | **Co-parent / household abuser** | That someone is seeking help, DV-related searches | `user_id` keying (never `Student`); nothing in shared views or notifications; generic email subjects; quick exit; no URLs with search text; device-only save is clearable; account setting "hide Localz from my menu". |
| 4 | **Shared or seized device** | Browser history, localStorage, open tab titles | POST searches; generic page titles; `location.replace` quick exit; device save opt-in, neutral key name, 90-day expiry. |
| 5 | **Server logs** (Loki, Fly, nginx) | Search text, eligibility answers, profile fields | Nothing sensitive in URLs; chatbot tool logging allowlisted per tool; a backend test that runs the profile/search endpoints and asserts no profile field or query text appears in captured log records; never log request bodies on these routes. |
| 6 | **Third-party scripts** (GA4, Faro RUM) | Page paths, URLs, interactions | No GA in Localz; Faro either off in Localz or limited to errors with `scrubUrl`; no session replay ever. |
| 7 | **AI providers** (chat, extraction, translation) | Free-text disclosures in chat | Extraction/translation only see public resource content; chat disclosure in the UI; provider retention checked; no profile data sent unless the signed-in user asks about their own matches. |
| 8 | **Email provider** | Who is receiving help alerts | Generic content, tracking off, minimal data to provider (address + generic body). |
| 9 | **Insider / admin / API keys** | Profiles | No endpoint returns another user's profile; no permission key in `permissions.py` grants it (so no role or API key can ever have it); the Data Audit portal excludes these tables; super admins see only counts ("N saved profiles"). |
| 10 | **Analytics re-identification** | A person's needs pieced together from tallies | Marginals only, county not ZIP, day granularity, scrubbed text with k≥5, no session ids. |
| 11 | **Content poisoning** (a scraped page or a submission with a scam phone number or link; prompt injection into the extraction or chat model) | Not a data leak but the same harm: vulnerable people sent to scammers | Source allowlist; changed phone/URL on an existing record held for review; new organizations from low-trust sources held for review; link domains checked against the org's known domain; never list services that charge up-front "application fees"; extraction output validated against the tool schema; "Something wrong?" report link. |
| 12 | **Legal demands** (subpoena, immigration enforcement request) | Whatever we hold | Data minimisation is the real defence: immigration status is never collected; profiles are deletable instantly; no search logs tied to people. Publish a short transparency note; have counsel review before launch. |
| 14 | **Provider portal** (hijacked or fake provider account; confidential shelter address exposure) | Scam listings; a survivor's shelter location | Verification before publishing (v1: a reviewer calls the listed number); contact/address/phone changes held for review; change log with one-step revert; confidential addresses encrypted in their own table, never sent back even to the provider, and excluded from every public schema, search and the change log - `test_no_public_endpoint_ever_returns_a_confidential_address`. |
| 13 | **Shared students' data model** | Cross-guardian inference via schools/kids | Services profile never reads from or writes to `Student`, `GuardianStudentLink`, or `Notification`; enforced by a test. |

## Build order

0. **Before code:** draft the `/privacy` Localz section and the data
   protection assessment; pick an email provider. (NJ 211 outreach waits
   until there's usage to show.)
1. **Shell + public search:** `frontend/localz/` app, nav swap, category
   pages, Help Now strip, quick exit. `backend/resources/` with the
   **NJ 211 adapter first**, then `page_extract_sources` and `csv_sources`
   (Family Success Centers, county boards, HRSA sites, a curated list of ~30
   statewide programs entered by an admin). Search tallies. Translation.
1b. **Provider portal:** required core, claim + verification, the admin
   onboarding approval queue and change-review queue, quick updates, the 90-day confirmation email (needs the email
   provider from step 0).
2. **Eligibility check:** `program_rules`, `poverty_guidelines`, the
   criteria vocabulary, extraction + review queue, the in-browser matcher.
3. **Device save**, then **account profile** with consent records,
   encryption, the account section, deletion and expiry.
4. **Alerts** (email provider) and **chatbot tools**.
5. **Approach NJ 211** with usage numbers for a formal feed (HSDS via the
   National Data Platform); switch `nj211_sources` to `hsds_sources`.

## Owner decisions

- **Brand:** everyone calls it Localz. It stays at
  `schoolz.sitenaut.com/localz/` for months to come; its own site comes
  eventually, and the auth hand-off is planned then, not now.
- **Closest first, within a radius the visitor picks** (2, 5, 10, 20 or 50
  miles; 20 by default), or **Statewide** for no limit. A county is too broad
  for someone without a car. Distances are measured on the device: the point
  never leaves it. The server hears the county and a box around the radius
  snapped outward to whole half-degrees (`routers/resources.py` `GRID`,
  `/resources/nearby`), returns every match placed in that box, and the
  phone sorts them; listings with no place (hotlines, statewide programs,
  confidential shelters) follow, via `/resources/search` with `outside`.
  Category and type counts stay county-wide. ChildCareNJ listings, and
  addresses a provider types, are placed at their ZIP's center
  (`resources/places.py`): never the home of a family child care provider.
- **Reviewer role: "Localz reviewer"**, a `Role` holding `resources.view`
  and `resources.manage` (onboarding approvals, change review,
  verification, merges). Added to `permissions.py` with the provider
  portal; migration 0107 seeds the role only if none by that name exists.
- **Learn English is its own category** and nav button, second after Food:
  English classes matter to a lot of the families Localz serves. It takes the
  ESL and literacy codes plus any listing whose own name or description offers
  ESL (`categories.ENGLISH_TEXT`), and searches in everyday words ("English
  classes", "clases de inglés", in every Localz language) also match it
  (`resources/search_terms.py`).
- **Alert emails** stay generic by default; a separate opt-in (its own
  consent purpose, `services_alerts_named`) includes program names.

## Open questions for the owner

- Who reviews copy and categories from the community side before launch?
