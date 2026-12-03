# Onboarding crawl guide

A checklist for onboarding a brand-new district/school into schoolz: what data
points to go looking for, on which pages, in what shape, and how to pull each
one out once found. Read this **before** starting a new onboarding pass, and
follow it as a literal crawl procedure — don't rely on memory of "how Audubon
worked," because the next district's platform choices will differ in at least
one axis.

This is a companion to the `data-sources` skill, not a replacement - that skill
documents confirmed implementation detail per source (the code that already
exists); this doc is the **procedure**: where to look for each data point on a
school/district you haven't onboarded yet, and which shape you're likely to
find. Per-platform and per-district findings live in `docs/platforms/` (see
"Platform notes" at the end). When you confirm a new shape for something
already covered, update the matching file in the same PR - that's the whole
point of keeping it.

## How to actually do a crawl

For each school and district site, in order:

1. Fetch the homepage and every top-level nav link (`Our School`, `About Us`,
   `Departments`, `Parents`, `Academics`) via the scraper
   (`scraper_client.fetch_html` / `POST /fetch-html`, `wait_for_selector="a"`
   is usually enough — most district CMSs, Finalsite included, server-render
   the page shell even when a widget inside it is client-rendered).
2. Grep the rendered HTML for these signal strings (case-insensitive) and
   follow every match: `smore`, `resource-manager`, `arbiterlive`,
   `arbiterwebsites`, `ptboard`, `givebacks`, `schoolcafe`, `calendar.google`,
   `.ics`, `bigteams`, `digitalsports`, `gobound`, `nutrislice`,
   `fdmealplanner`, `myschoolplate`, `healthepro`. Each one identifies a whole
   category below.
3. For any page that looks like a listing/archive (newsletters, events,
   bulletin board), don't just read the first link — check whether the
   listing itself is the stable thing to track (see "Track the page, not the
   link" below) before wiring a single URL.
4. When a link on the district's own site goes to a **white-labeled**
   platform (its own branded domain instead of the platform's own domain —
   `audubonathletics.com` instead of `arbiterlive.com`, `easternvikings.
   arbiterwebsites.com`), that branded site's own homepage almost always
   links back to the *real* platform URL somewhere (a "Calendar"/"Schedule"
   link) — fetch it and grep for the platform's real domain rather than
   assuming the branded domain is unsupported.
5. Plain `curl`/httpx first, the scraper (Playwright) only when the first
   attempt comes back empty or 502s. Confirmed real: Audubon's own
   attendance-calendar redirect 502'd repeatedly through the scraper
   container but succeeded immediately via plain httpx — some sites'
   anti-bot rules apparently treat a headless-browser fingerprint worse than
   a bare GET. If the scraper fails on a URL that looks like it should be
   simple (a redirect, a static page), retry with plain httpx before
   concluding the source doesn't work.

## Done means the scan works, not that the source exists

The first pass over six districts confirmed each feed and shortname by hand
and still shipped five broken scans, found only by importing locally and
running every job: a staff directory at a path the scan never tries, a
SchoolCafe site whose name the matcher couldn't pair, a calendar page whose
"calendar PDF" was a budget, a calendar page still linking last year's PDF
first, and a marking-period layout no parser read. **Import locally and
run-now every job before calling a district onboarded.** That includes the
town and county calendars for `/local`, which aren't part of the district
seed. See "Town and county calendars" below.

Don't read filenames out of a whitespace-splitting grep: `[^" ]*\.pdf` turned
"User Friendly Budget 26-27.pdf" into `26-27.pdf`, which read as a calendar.
Print the whole href and the link text.

## Track the page, not the link

The single biggest recurring mistake this guide exists to prevent: **tracking
a URL that will go stale, instead of the stable page location that always
points at whatever's current.** Confirmed real, twice independently:

- A Smore newsletter issue URL (`app.smore.com/n/<code>`) changes every time
  a new issue is published — the school edits their *own webpage* to point
  at the new issue, but the literal issue link they had you track dies.
- A district's own PDF attendance-calendar URL (`resources.finalsite.net/
  .../AudubonCalendar26-27-*.pdf`) gets a new CDN hash every year — the
  wrapper page (`/about-us/2026-27-attendance-calendar`) that redirects to
  it is what stays linked from the nav.

Whenever a source is "the current issue of X" rather than "a fixed document,"
ask whether there's a stable page that resolves to the current one, and track
*that* instead. See "Newsletters" below for the concrete patterns.

---

## District & school basics

**Fields:** `District`/`School` name, address, phone, website_url, logo_url,
school_type, towns.

**Where:** the school's own homepage footer (`<footer>`, `.fsLocationAddress`
on Finalsite — the page has *two* `<footer>` elements, one hidden, so wait on
`.fsLocationAddress` specifically, not `footer`). Logo is the first `<img>`
in `<header>`, skipping a Google Translate badge some sites embed first.

**Method:** `services/school_info.py`, deterministic. It reads Finalsite's
`.fsLocationAddress` widget and, before that, Smart Sites, eSchoolView,
Edlio (including the `.enf-address` footer some Educational Networks sites
use) and Presence footers and a WordPress header. Any other footer (most
Educational Networks templates, Catapult, Weebly) isn't read:
`school_info.scan` warns on every run there, so type the address and phone
into the seed.

---

## Bell schedules

**Fields:** `School.start_time`/`end_time`/`early_dismissal_time`/
`delayed_opening_time` (flat summary strings) and `School.bell_periods`
(structured, `dict[variant] -> list[{name, start, end}]`).

**Where:** `/our-school/bell-schedule` is the confirmed URL pattern on
Finalsite sites with a dedicated page (Audubon's three schools all use it).
Elsewhere it may be embedded on a general "Our School" or "Parents" page
instead — search for "bell schedule" or "dismissal" text if the dedicated
path 404s.

**Also sometimes genuinely not published anywhere** — same finding as
Absence/attendance reporting below: a thorough per-school pass across all
11 Collingswood/Oaklyn/Woodlynne schools (Apptegy platform) found no
"Bell Schedule," "Hours," or "Dismissal" page or nav item anywhere. Don't
keep digging past a real nav-based search on this platform; a printed
handbook PDF not linked from the nav is the likely real source, out of
scope for a plain crawl.

**Shapes confirmed real:**

- **Single flat schedule** (most elementary schools): one arrival/dismissal
  time per schedule type. Populate the four flat fields directly.
- **Real `<table>` markup with grade-band columns** (Audubon HS: grades 7-8 /
  9-10 / 11-12 have genuinely different clock times for some periods, not
  just a different lunch slot). **Always fetch the raw HTML and find the
  actual `<table>` — do not trust a flattened/whitespace-collapsed text dump
  for a multi-column table.** A text extraction silently interleaves columns
  (confirmed: a `re.sub('<[^>]+>', ' ', html)` pass turned a 3-column table
  into garbled "Periods 4/5" labels that looked like combined blocks but
  were actually a *different, single-column* early-dismissal table). Parse
  with BeautifulSoup's actual `<td>` cells, not text-flattening.
- **Grade-banded storage**: populate `bell_periods["regular"]` with one
  representative band (whichever covers the most students, or the
  numerically middle band) for callers with no student context (the public,
  school-wide Today card), *and* `bell_periods["regular_grades_X_Y"]` for
  every band that actually differs (schemas.py's `_BELL_PERIOD_VARIANTS`
  needs the new band-suffixed keys added if this is a new split — follow the
  precedent of `long_block_delayed_opening`/`long_block_early_dismissal`
  from migration 0055, don't invent a new mechanism). A signed-in student's
  own captured schedule resolves its correct band automatically via
  `bell_schedule.period_name_by_start_time` (merges every band's start-time
  → label mapping) — no grade-detection needed, since `Student.grad_year`
  isn't even reliably set below 9th grade.
- Real typos happen in source tables (`"10:19 am - 1-:54 am"` — obviously
  meant `10:54`, given the stated "35 Minute Periods" rule). Correct the
  obvious value; note the correction doesn't need to survive as a comment
  once entered, since the derivation is checkable against the page directly.

**Verify:** after populating, sanity-check the merged/representative table
against the real page numbers by eye — the multi-column-table gotcha above
is the single easiest bell-schedule mistake to make.

---

## Lunch menus

**Fields:** `LunchMenu`/`LunchMenuItem` (district-scoped, per school_type +
meal_type) or `District.schoolcafe_shortname`.

**Where:** `/departments/food-services` (Finalsite pattern) or similar.

**Shapes confirmed real, check in this order:**

1. **SchoolCafé** (`schoolcafe_shortname`) — the food-services page links
   `schoolcafe.com/<SHORTNAME>/menus` directly with the shortname visible in
   the URL: easy, wire it straight in. If the page instead links the
   **generic** `schoolcafe.com/menus` with no shortname baked in, the
   district may still be on SchoolCafé but hasn't published a direct link —
   **verify against the real public API**
   (`https://webapis.schoolcafe.com/api/GetISDByShortName?shortname=X`)
   before guessing a shortname pattern from other districts' naming (tried
   ~15 plausible guesses for Audubon, zero hits — the district apparently
   isn't in SchoolCafé's public directory even though its neighbor
   Barrington, same vendor Nutri-Serve, resolved on the first real guess).
   Common patterns confirmed real across this codebase's districts:
   `<TOWN>PSNUTRISERVE`, `<TOWN>TWPPSNUTRISERVE`, `<TOWN>SDNUTRISERVE` — but
   treat these as a starting point to verify, not a rule.
2. **Direct district-published PDFs**, one per (grade band, meal type) per
   month, discovered by `services/lunch_menu.py`. Two real filename
   conventions exist:
   - Hyphenated (`September2026-ES-Lunch.pdf`) — the original, already
     handled.
   - No hyphens, spelled-out band, "...Menu" suffix
     (`September2026ElementaryLunchMenu.pdf`,
     `September2026JH-HSLunchMenu.pdf`) — also handled now (Audubon).
   A **new** convention needs its own regex added to
   `_classify_pdf_link`/`_PDF_FILENAME_RE2` rather than trying to force it
   into the existing pattern.
   **Also check whether the links on the page are direct `.pdf` hrefs or
   Finalsite `/fs/resource-manager/view/<uuid>` wrappers** — the latter
   needs `_resolve_resource_manager_links` to follow the redirect first; a
   plain `href=".pdf"` scan silently finds zero PDFs on a page that only has
   wrapper links.
3. **FD MealPlanner** (`fdmealplanner_location`) — a specific vendor
   (confirmed: Whitsons, Haddon Township). Its `/meals` endpoint answers a
   bare request with no auth; only the initial org lookup needs the
   client-side-encrypted token, a one-time thing at onboarding.
4. **School-scoped, no district pipeline** — `LunchMenu.school_id` set
   directly, for a school with none of the above (rare).
5. **One unbanded, all-grades PDF** (Evesham: `.../September_2026.pdf` on
   `/lunch-menu`). No grade band in the filename, so a bare month+year is
   taken as the menu for **every** school type the district has
   (`discover_current_menus(school_types=...)`, one parse shared across the
   types). Siblings such as `..._lunch_spreadsheet.pdf` /
   `..._breakfast_spreadsheet.pdf` are nutrition tables, not menus, and are
   skipped by `_NOT_A_MENU_RE`.
6. **Abbreviated month, two meals, Spanish twins** (Merchantville:
   `MERSept26LunchMenu_1.pdf`, `MERSept2026BreakfastMenu.pdf`, each with a
   `...SPA` twin) on `/cafeteria`. A school-code prefix is glued to a 3-letter
   month and a 2- or 4-digit year, so `_classify_abbreviated_pdf_link` finds the
   month by its first three letters and skips the `SPA` twin. Breakfast and
   lunch are kept separately (current month and later per meal) and fanned out
   to every school type, as in shape 5.
7. **A per-school vendor or menu page** — Nutrislice (`nutrislice_location`),
   MySchoolPlate (`myschoolplate_location`), Health-e Pro
   (`healthepro_location`), or a school's own page of menu files or pictures
   (`presence_menu_page_url`). Each is a school seed field with its own scan;
   the `data-sources` skill, or the vendor's module in `services/`
   (`healthepro.py`), says how to find its id.

**SchoolCafé quirks:** the shortname can be misspelled by the vendor
(Lenape: `LenapeRegionlHighSDNutriServe`, no "a" in "Regional") — verify with
`GetISDByShortName`, don't correct it. A regional district may list one
site named after the district itself rather than one per school; when
`GetSchoolsList` returns exactly one site the scan applies it to all the
district's schools.

**A shortname that resolves is not proof of menus.** Rancocas Valley's
resolves to a deactivated ISD (`ZZZRANCOCAS VALLEY`, `Status` false);
Hainesport's and Lumberton's resolve but `GetSchoolsList` returns `[]` (a
payments account, menus elsewhere). Check the schools list before wiring one.
When no shortname guess hits, `GetISDBySearch/<name>/<state>` (the search box on
schoolcafe.com/menus, name before state) lists districts by name.

---

## District/school calendar (closures, early dismissals, holidays)

**Fields:** `SchoolContentItem` (scope=district or school) via
`District.ics_feeds` / `services/district_calendar.py`.

**Where and shapes, check in this order:**

1. **Finalsite calendar-manager widget** (`/fs/calendar-manager/events.ics?
   calendar_ids[]=N` or `?feed_id={uuid}`) — the most common pattern in this
   codebase's districts so far (Voorhees, Eastern, Cherry Hill). The widget
   **never puts this URL in the page HTML** — the "Subscribe" button hands
   it to `navigator.clipboard.writeText()` via JS. Found by scripting a real
   Playwright click and intercepting that write, not by guessing. Once
   found, `calendar_ids` are small sequential integers (1-2 are often
   Finalsite's own sample/test calendars, but several districts' real
   calendars are 1 or 2, so check their names before skipping them) —
   enumerable by trying a range once you have the base URL pattern.
   **A district may not expose this widget at all** (confirmed: Audubon's
   `/calendar` page returned only empty sample-calendar IDs on every guess)
   — don't sink much time guessing `calendar_ids` past a handful of
   attempts; move to the next shape.
2. **Embedded Google Calendar(s)** (confirmed real: Audubon, via an
   `<iframe src="calendar.google.com/calendar/embed?...">` on the school's
   own "Public Calendar" page — a page whose *name* gives no hint this is
   what it is). The calendar id(s) are base64-encoded in the iframe's `src`
   query string (`src=` param(s), decode with `base64.b64decode`, padded to
   a multiple of 4). Fetch as standard iCal:
   `https://calendar.google.com/calendar/ical/<urlencoded-id>/public/
   basic.ics` — this is a **plain public endpoint, no auth**, and the
   existing `services/district_calendar.py` (`fetch_district_calendar`)
   already parses any generic iCal URL with zero code changes needed, since
   it just uses the standard `icalendar` library. A school's calendar page
   may embed **two** Google Calendars — a school-specific one and a
   district-wide one — wire both, the school-specific one with
   `IcsFeed.school_slug` set.
   **This is a better source than a PDF calendar when both exist for the
   same content** — it's structured, covers a full year forward, and often
   includes items (Board meetings, SEPAC) a hand-typed PDF doesn't.
3. **A published PDF attendance/school calendar**, redirect-wrapped the same
   way lunch PDFs are (`/about-us/<year>-attendance-calendar` → a
   `resources.finalsite.net` PDF). Useful as a fallback when neither ICS
   shape exists, or as a cross-check. Read via Claude's native PDF document
   support (`{"type": "document", "source": {"type": "base64", ...}}`) —
   this is genuinely legible to Claude directly, don't bother with OCR/
   vision-on-images. **Prefer a Google/Finalsite ICS feed over building PDF
   extraction** if one turns out to exist too — check for both before
   committing to the PDF-parsing path, since the PDF is strictly less
   structured and won't self-update its URL next year (see "Track the page,
   not the link").
4. **A Google Doc** (`School.events_doc_url`, `school_events_doc.scan`,
   confirmed real: Cherry Hill West, embedded on an activities site Google
   Sites renders client-side, so a generic crawl never sees it linked).
   Regex-parsed by column position in the doc's own `txt` export, no model.
   Not a seed field: set it with `PATCH /schools/{id}`.

---

## Newsletters (Smore, or a bulletin-board equivalent)

**Fields:** `SmoreNewsletter` + `SmoreBlock` + `SchoolContentItem`, via
`services/content_extractor.py`'s extraction pipeline — shared across every
shape below through `SmoreNewsletter.source_type`.

**Shapes confirmed real, in order of how you'll actually find them:**

1. **A literal Smore issue link** (`source_type="smore"`, the original/
   default) — `app.smore.com/n/<code>`. **This is almost always the wrong
   thing to track long-term** — see "Track the page, not the link." Confirmed
   real: at least 7 of ~12 tracked schools in one representative 3-week span
   needed a brand-new URL at least once. Only use this directly when there's
   genuinely no stable page linking to the current issue (rare).
2. **A school's own "Newsletter Archive" page** (`source_type=
   "smore_archive"`) — lists every past issue itself, confirmed real two
   ways:
   - **Direct dated links** (Cooper Elementary): each issue's link text
     *is* its publish date (`"September 10, 2026"`). Pick the max parseable
     date.
   - **A link to a Smore AUTHOR profile instead** (Clara Barton Elementary):
     the archive page links only `smore.com/u/<username>` — a *second*,
     client-rendered Smore page (needs the scraper, `wait_for_selector=
     'a[href*="smore.com/n/"]'`) listing every issue that person has ever
     published, as thumbnail cards with **no date in the link text** — the
     date is a nearby `"Last edited <date>"` string a few DOM levels up
     from the link, not on the anchor itself.
   - **Neither of the above** (Haviland Avenue, a third real shape): an
     accordion page where each issue sits under its own `<h2>` tab titled
     with the date (`"September 25th"`, no year) and the link text is just
     a generic label (`"HAS Newsletter"`). No reliable date to parse from
     either the link or nearby text without inferring a year for a
     bare month/day — the safe fallback (last matching link in document
     order, since a real archive lists oldest-to-newest) already resolves
     this correctly; don't over-engineer year-inference here.
   - **A single always-current embed, no listing at all** (confirmed real:
     Rohrer Middle's own homepage, Jennings's `/our-school/newsletter` page)
     — the page just embeds `secure.smore.com/n/<code>?embed=1` directly and
     the school replaces that one embed in place each issue, no archive of
     past issues visible anywhere. Trivial for the resolver (exactly one
     `smore.com/n/` candidate on the page, picked automatically with no
     date logic needed) — point `smore_archive` straight at that page.
   - **Newest-first with the date as plain text *before* the link, not
     inside it** (confirmed real: Audubon HS's shared `/newsletters` page
     for multiple newsletters) — e.g. `March 2026 <a href=".../m8wrz">
     https://app.smore.com/n/m8wrz</a>`, then `Winter 2026` below it. The
     link text is just the bare URL. **This one is dangerous**: the
     document-order fallback assumes oldest-first (true for Cooper, false
     here), so a newest-first page with no date signal *silently resolves to
     a stale, older issue* instead of failing loudly.
     `_pick_current_issue_link` now reads a date in the text immediately
     before the link (`_leading_text_date`) and an explicit label
     (`"CURRENT ISSUE OF THE COUNSELOR'S CORNER"`, `_is_marked_current`),
     plus an accordion panel's date title (Lawrence Middle) and a
     newest-first list of bare month names (Lawnside). But this page mixes
     several newsletter series, and nothing filters by series, so it still
     isn't safe to wire in as one source.
   - **A single always-current `<iframe src=...>` embed, no `<a href>` at
     all** (confirmed real: Jennings Elementary's `/our-school/newsletter`
     page) — same trivial case as the plain-embed-page shape above, just
     rendered as an iframe instead of a link. `_pick_current_issue_link`
     checks both `a[href]` and `iframe[src]`.
   Every shape above routes through `services/smore_parser.py:
   discover_current_issue_url` once its detection strategy exists - no
   per-school code, just point the URL at whichever page you found. **But
   verify which shape you actually found before wiring it in** - the
   newest-first case above shows why assuming "found *a* listing page" is
   safe to wire in unread.

   **Migrating an already-tracked literal issue link to `smore_archive`
   changes that row's `url`.** The seed importer matches an existing
   `SmoreNewsletter` by exact URL - change the URL in the seed file and
   re-import, and it creates a **second**, duplicate row (with its own
   duplicate scan job) instead of updating the first, leaving the old
   literal-link row orphaned rather than replaced. Confirmed real, caught
   only by re-checking the DB after import rather than trusting the
   import summary's counts. After a migration like this, always verify
   there's exactly one `SmoreNewsletter` per school afterward and delete
   the orphaned old one (`DELETE /smore-newsletters/{id}`, which also
   removes its scan job) if a duplicate appears.
3. **A running bulletin-board/"virtual backpack" page** (`source_type=
   "virtual_backpack"`, confirmed real: Audubon, ~180 flyer/event links that
   only ever accumulate, never a single "current issue"). Each link is a
   Finalsite `/fs/resource-manager/view/<uuid>` wrapper redirecting to a
   PDF (or occasionally an external site — "Register Here" style). Dedup by
   the wrapper's own resource id (stable, no network call needed to check
   "have we seen this"), *then* resolve new ones. **Important: disable
   stale-year date correction for this source type** — `_correct_stale_year`
   assumes an old-looking date means reused flyer artwork in *this week's*
   Smore issue, which is true for a weekly newsletter but false for a
   permanent archive where most links genuinely are old. Getting this wrong
   fabricates false future events out of real historical flyers (confirmed:
   a 2024 flyer became a fake "October 2026" event on the first run before
   this was caught).

**Extraction detail regardless of shape:** most flyer links resolve to a PDF,
not an image — use `_document_extract` (Claude's native PDF support), not
`_vision_extract` (image-only). A link's title text alone often already
carries the date ("Movie Night Oct 2nd") — the PDF content only matters when
the title doesn't (bare "Flyer").

---

## Staff directory / who to contact

**Where:** `/contact-us` (Finalsite). Pagination (`?const_page=N`) *looks*
server-side but is entirely client-side — re-fetching page 2's URL directly
returns page 1's content. Must use `scraper_client`'s paginated fetch (one
held browser session, click `.fsNextPageLink`), not a plain per-page GET.

**Method:** `services/staff_roster.py`, `services/staff_roles.py`
(`classify_role` for the narrow contact-grid mapping, `classify_directory_category`
for the broader directory filter chips) — both keyword-map-based, generic.
Check whether the site has **titles** on each entry; if not (Voorhees-style,
just names + links), a school's own separate "Contact Us" page may need one
Haiku call to extract nurse/principal/etc. (`services/contact_page.py`)
instead — but only entries with a verbatim email+name on that page count,
never a guess.

---

## Absence / attendance reporting

**Fields:** `School.absence_method` (`phone`/`mailto`/`portal`/`other`) +
the corresponding phone/email/portal_url/instructions.

**Where:** search the school's own pages for "attendance," "absence," or
"report an absence." Shapes confirmed real: a dedicated phone line
(sometimes different from the main office number), a portal (Genesis,
ParentSquare — `parentsquare.com/schools/<id>/parent_absence_reporting`),
or a `mailto:` with prefilled body.

**Search linked Google Docs, not just nav pages.** Merchantville publishes its absence instructions only in an attendance Google Doc linked from a support-resources page; fetch the doc's `/export?format=txt` and grep it for "absen" and "attendance" before concluding nothing is published.

**Caution:** a bare main-office phone number is a *fallback guess*, not a
confirmed absence line, if no dedicated attendance page/instructions were
found — mark it as such rather than presenting it with the same confidence
as a verified dedicated line (confirmed real gap: Audubon's three schools
only had a Genesis-portal mention and main office numbers, no explicit
dedicated attendance phone confirmed on any of their pages).

**Sometimes this information genuinely isn't published anywhere on the
public site at all** — confirmed real: a thorough per-school pass across
all 11 Collingswood/Oaklyn/Woodlynne schools (Apptegy platform) found zero
dedicated attendance page, phone, or email on any of them; the only related
pages were board-policy legal text with no actionable contact info. Every
school links a Genesis portal, which is *plausibly* the real reporting
channel by analogy with other Genesis districts in this system, but that's
an inference, not a confirmed instruction on the page — don't write it in
as `"portal"` with confidence it doesn't have. Leaving `absence_method`
null and noting the gap honestly is correct here, not a research failure to
push harder on. (A handbook PDF linked from a "Documents" page might still
have it — worth a follow-up pass specifically through those PDFs if this
data is ever prioritized, since the nav-only crawl this guide describes
doesn't open documents.)

**`absence_method`/`absence_phone`/`absence_emails`/`absence_portal_name`/
`absence_portal_url`/`absence_instructions` are not settable through the
normal admin `PATCH /schools/{id}` endpoint** — `SchoolUpdate` doesn't
expose them, unlike the four bell-schedule time fields (`start_time` etc.),
which *are* PATCH-able. Absence fields can only be written by the
seed-file import path (`POST /admin/config/import`, `admin_config.py`),
which writes the model directly. Confirmed real: a PATCH with
`absence_phone` set in the request body silently drops that field with no
error - the response comes back with it still null. When filling in
absence data discovered this way, edit the seed file and re-import; don't
expect a plain PATCH to do it.

---

## Athletics (and band, if the district schedules it alongside sports)

**Fields:** `School.athletics_url`, feeding `services/arbiter.py` when it
resolves to a real ArbiterLive entity.

**Where:** the school's own `/athletics` page, usually linking an outbound
athletics site.

**Shapes confirmed real — `entity_id_from_athletics_url` recognizes all
three, but a *white-labeled* athletics site needs one extra hop to find
any of them:**

1. `arbiterlive.com/m/team/<id>`
2. `arbiterlive.com/Teams?entityId=<id>` (confirmed real: Cherry Hill East/
   West's own stored link was this shape, and the earlier version of this
   module didn't recognize it at all — their scan job was silently never
   created despite the URL "looking" valid. **Always re-verify an existing
   `athletics_url` actually resolves via `entity_id_from_athletics_url`
   before assuming it's covered**, don't just check that the field is
   non-null.)
3. `arbiterlive.com/School/Calendar/<id>` (confirmed real: Audubon HS,
   Eastern Regional), or the bare `arbiterlive.com/School/<id>` (Bordentown
   Regional)

**White-labeled ArbiterLive domains** (`<district>athletics.com`,
`<mascot>.arbiterwebsites.com`) are real ArbiterLive sites under a custom
domain, but `entity_id_from_athletics_url` can't extract an id from the
branded domain itself — fetch the branded site's own homepage and grep its
links for `arbiterlive.com`; it reliably links back to one of the three real
shapes above (its own "Calendar" or "Schedule" link).

**When the site links nothing,** search ArbiterLive's own school search:
`GET https://www.arbiterlive.com/m/search?searchString=<name>&state=NJ`. It is
server-rendered (a plain GET works, no browser) and each result links
`/m/team/<id>`, with the town after the name ("Winslow Township Middle School
Atco, NJ"). Search the district's distinctive word, not the full name: one
"Winslow" search returned the high school, middle school and all six
elementaries. `GET /m/searchsuggest?q=<name>` gives the same entities as JSON
(`entityId`, `name`, `location`) but with no state filter. The older
`/School/Search` (GET or POST, field `searchString`) now returns a page with no
results, which is why middle-school ids used to come
from the owner (all four Rancocas Valley feeders' did). A listed entity is
not proof of a schedule: count its events (`services/arbiter.fetch_events`)
before setting `athletics_url`. Most elementary entities have none
(Winslow's six, Lawnside, Waterford: 0), and an entity can hold only the games
opponents entered (Eastampton 6533: 4 of about 14), so count them against the
school's own schedule too.

**Band coverage:** confirmed real — when a school's real ArbiterLive entity
resolves, band events already come through the *same* combined calendar feed
as every sport (`"title":"Band - Coed Varsity"`, its own `sportId`). No
separate integration needed; this was purely a "does the entity id even
resolve" problem, not a "band isn't tracked" problem.

**"BigTeams" (`<school>.bigteams.com`) is also just ArbiterLive white-label
branding** — confirmed real: Haddon Township HS's `bigteams.com` site's own
homepage links `arbiterlive.com/School/Calendar/<id>` exactly like
`audubonathletics.com`/`easternvikings.arbiterwebsites.com` do. A search
engine describing a school's site as "on BigTeams" is *not* evidence it
needs a different integration - always fetch the branded site's own
homepage and check for a real `arbiterlive.com` link before concluding a
platform is unsupported (an earlier pass of this guide wrongly wrote
Haddon Township off as unsupported based on search snippets alone, without
actually fetching the site - a five-minute mistake, caught and fixed the
same session).

**`<school>.digitalsports.com` ("Powered by VantageSportz") is a separate
platform, supported since Wood-Ridge** (`services/digitalsports.py`): set
`athletics_url` to the school's own `digitalsports.com` site and
`athletics_calendar.scan` reads it week by week (`source="digitalsports"`,
hidden by default like Arbiter games). It was first seen alongside a BigTeams/
Arbiter link at Haddon Township HS, where the Arbiter link was enough; use
DigitalSports only when that is the school's real schedule.

**Greater Middlesex Conference schools are almost all on DigitalSports**, and
any member's site lists every member's under a numeric host in its school
dropdown (`<id>.digitalsports.com`; a school may link a vanity host for the
same site, e.g. `johnpstevensathletics` = 64755). Known: Carteret 62295,
Colonia 61318, Dunellen 73591, Edison 73224, Highland Park 65955 (its middle
school 289628), J.P. Stevens 64755, JFK Memorial 63327, Metuchen 75610,
Middlesex 75509, New Brunswick 50863, North Brunswick 52357, Piscataway
50056, South Brunswick 67718 (Crossroads 289630), South Plainfield 67688,
Spotswood 78280, Woodbridge 61956. Over the same weeks it usually had more
games than ArbiterLive (Spotswood and Old Bridge were the exceptions). Middle
school teams are told apart by name ("Middle School Blue", "Middle School -
Gray", "Junior High"), so a high school and its middle school share the host;
three middle schools sharing district-wide teams (Piscataway) all show them.
A site can double as a facility calendar (South Brunswick's ~360 club
meetings and room bookings, kept as events behind the sports toggle). The
conference's rSchoolToday "genie" calendars are unsupported.

**GoBound (`gobound.com/<state>/schools/<slug>`) is supported through its
calendar subscription link only** (`services/gobound.py`). Its pages, its API
and its beta site refuse anything that isn't a browser, so a crawler can't read
or search it: don't try, and don't guess links. Ask the owner for the link,
made on gobound.com: the school's **Calendar**, the subscription icon (top
right, next to print), **Include Practices** off, every activity except
**School Events** (no-school days and dances the district calendar already
has), **Generate Calendar Link**, **Copy Calendar Link**. The link
(`.../calendar/ical/<token>`) goes in `athletics_url`; parents are shown the
school's GoBound page instead. The feed's other events (practices, rehearsals,
clubs, room bookings) are kept with the games, behind the sports toggle; set
`arbiter_events_calendar` only when they are real school events (Williamstown's
dances and class trips). A high school's page usually carries its middle
school's teams and building too ("7th Grade", "8th Grade", "MS Red"): give the
middle school the same link and the scan splits them. A school with no page of
its own may still be in its **conference's** calendar (Tri-County Conference,
Burlington County Scholastic League), which has league games only: use that
link with the school's team names after `#`, every spelling the feed uses
(`#Deptford|Deptford High School`). Compare against ArbiterLive before
choosing, over the next 180 days: Kingsway's own feed had 676 games, its
ArbiterLive entity 256; West Deptford's and Burlington City's GoBound pages had
far fewer games than ArbiterLive, and a conference feed misses non-league games,
so Pitman, Triton, Delsea and Northern Burlington stayed on ArbiterLive.

---

## PTA / PTO sites

Two platforms confirmed real so far, check for both (grep for `givebacks` and
`ptboard` per the crawl procedure above):

- **Givebacks** (`givebacks_shortname`) — documented in `services/givebacks.py`,
  crawled multi-page since a PTA's Givebacks site has no fixed page naming.
- **PTBoard** (`<subdomain>.ptboard.com`, `source_type="ptboard"` on
  `SmoreNewsletter`) — confirmed real: Haviland Avenue Elementary
  (`haspta.ptboard.com`). Public, no login, server-rendered. The home page
  aggregates every active item (forms & payments, announcements, signups,
  campaigns, open registration) into `.content-summary-section` cards of
  `.feed-item` rows — parse generically across every section rather than
  writing one parser per section type, since they all share the row shape.
  **A search for other tracked schools on PTBoard (subdomain guessing +
  the site's own `/prf/findschool` search) turned up nothing beyond
  Haviland** — don't assume it's worth guessing broadly for a new district
  without a specific link to follow, the hit rate was near zero. Two more
  turned up in later districts: Waterford's HSA (empty, its source disabled)
  and Swedesboro-Woolwich's PTO, whose `/ical/ptboard.ics` is wired as a
  calendar feed.

---

## Town and county calendars (for `/local`)

A district isn't onboarded until **every town in its `towns` list, and the
county, has been checked for a calendar** and either added to the prod
"Local events refresh" job or written down as skipped. The town's site is a
separate site from the district's: find it by searching "<Town> NJ official
website", not by guessing a domain. Of 56 towns checked in October 2026,
fewer than half had a calendar worth adding, so a skip is normal. An
unrecorded one isn't. Before anything else, check whether
`docs/LOCAL_EVENTS_SOURCES.md` "Town and county calendars" already lists the
town as added or skipped.

1. Fetch the town homepage and its calendar/events page (plain httpx first,
   then the droplet: several town sites 403 a plain GET but render fine
   through it, and some, like Gloucester City and Magnolia, only render from
   the residential Pi, which an entry asks first with `via_scraper` and
   `prefer_residential`). Grep for the platform, then use the matching source
   type. All of these are params entries, no code:
   - **CivicPlus** (`RSSFeed.aspx`, `iCalendar.aspx`, "Official Website" in
     the title) → `ical_sources` with
     `/common/modules/iCalendar/iCalendar.aspx?catID=<n>&feed=calendar`.
     **`catID` is one category, numbered per site.** Read the site's
     `/iCalendar.aspx` and pick its events category ("Main Events",
     "Community Events"), not its holidays or meetings. Don't use
     `RSSFeed.aspx`: it only lists the next ~2 weeks.
   - **CivicPlus on Drupal** ("Government Websites by CivicPlus" in a Drupal
     site's footer) → `ical_sources` with `upcoming_only: true`, on
     `/calendar/ical/calendar.ics` (Drupal 11, "HCMS") or the `webcal://`
     export linked from `/calendar/month` (Drupal 7). Not `/calendar/rss`: it
     lists only the next 10 entries. All of them so far are behind a
     Cloudflare challenge only the Pi gets past.
   - **Revize, new** (`_assets_/plugins/revizeCalendar`) → `json_sources`
     copying the `merchantville` entry, with the `webspace=` from the page,
     and `upcoming_only: true` (the handler returns years of history).
   - **Revize, old** (`calendar.php` holding a `calendar_app/` iframe) →
     `revize_calendar_app_sources`. `calendar_app/db/calendar_db_data.xml`
     lists its calendar ids.
   - **Joomla DPCalendar** → `json_sources` copying `evesham_township`.
   - **WordPress The Events Calendar** (`wp-json/tribe/events/v1/events`
     answers) → `tribe_sources`.
   - **Google Calendar embed** (`calendar.google.com/calendar/embed?src=`, or
     the Simple Calendar plugin `simcal`, whose event links carry the id in
     a base64 `eid`) → `ical_sources` with the calendar's public feed,
     `https://calendar.google.com/calendar/ical/<id, @ as %40>/public/basic.ics`,
     and `upcoming_only: true`. Not `gcal_sources`: the only API key the job
     has is phila.gov's own, sent with phila.gov's referer. The iCal reader
     doesn't expand repeating events, so a weekly series shows only its first
     date; on a town calendar those are mostly meetings and pickups anyway.
     Towns often run separate events, meetings and pickup calendars; add
     only the events one.
   - **EvoGov** (`/meetings/icalendar`) → `ical_sources` with
     `/meetings/icalendar/calendar/<id>/` and `upcoming_only: true`.
   - **Alpha Dog** ("The Official Website of <Town>, NJ - Home", AngularJS,
     `alphadogsolutions.com` in the footer) → `json_sources` on
     `/api/data/GetCalendarData` with `date_range_params`, `data_path: ""`,
     `upcoming_only` and `exclude_field_values: {"className": ["Meeting"]}`;
     copy `bayonne_city` in `hudson_local_events.json`.
   - **Apptegy / Thrillshare** (`thrillshare.com/api/v4/o/<org>/cms/events`
     in the page) → `thrillshare_sources` with that org id. It's not the
     school district's org.
2. Every town entry gets `default_categories: ["<town-slug>", "municipal"]`
   (hyphenated), `location: "<Town>, NJ"`, and **`skip_meetings: true`**.
   Without that, council and board meetings are most of what shows up.
3. **Test fetch** it (`POST /scheduled-jobs/test-fetch`, a dry run) and read
   the sample titles, not just the count. Skip a feed that is only meetings,
   trash/recycling pickups and tax due dates. That's most small towns:
   Laurel Springs, Bellmawr, Moonachie and Southampton were all skipped for
   it. Add the feed or the skip to `docs/LOCAL_EVENTS_SOURCES.md` either way.
   Test-fetch shows five titles per source, too few to see what an
   `exclude_title_patterns` drops; a local script over
   `local_events.pipeline._build_sources` and `filters.apply_filters` prints
   every kept and dropped title. Office closures stay (`filters.py`: parents
   plan around them), but a bare "CLOSED" that doesn't say what is closed
   can go.
4. Write the entries into `backend/seed/<county>_local_events.json` (shape:
   `mercer_local_events.json`) and import it to prod with the district
   seeds (`POST /admin/config/import`). The import merges each entry into
   the job by `name` and never removes one, where a hand-written `PATCH`
   replaces the job's whole params document. Don't rename an existing
   entry, because removing a name deletes its events.

---

## Deterministic parsers (no model call)

Marking periods, transportation, preschool locations/team, HS day rotation —
already documented in the `data-sources` skill. These are parsed with BeautifulSoup/pdfplumber specifically to
avoid a model mis-zipping which date belongs to which column; real gremlins
documented there (non-breaking spaces, weekday-prefixed dates, footnotes
glued onto dates) apply again on a new district's version of the same kind
of page. Check that section before assuming a new district's version needs
a novel approach — the parsing *pattern* usually transfers even when the
exact page layout doesn't.

**HS day rotation has two genuinely different real pathways — check both
before concluding a district needs the PDF one:**

1. **A district-published PDF** (`District.hs_rotation_url`,
   `services/hs_rotation.py`, `hs_rotation.scan`) — confirmed real: Cherry
   Hill's shared East/West "Day Schedule" PDF, parsed with pdfplumber word
   coordinates. This is the pathway to reach for when rotation days *aren't*
   already showing up any other way.
2. **Rotation days as regular calendar events**, already flowing in through
   the district's normal `ics_feeds` / `district_calendar.scan` — confirmed
   real: Eastern Regional's calendar publishes titles like `"Day 3 ( 3, 4,
   1, LL, 7, 8, 5)"` directly as event summaries on one of its calendar_ids
   (`services/rotation_day.py` reads these from `SchoolContentItem.title`,
   numbered or lettered, "Day C" or "C Day", the same way it reads any other
   calendar event - no separate scan or
   `hs_rotation_url` needed at all). **`District.hs_rotation_url` being
   null does NOT by itself mean rotation data is missing** - check for
   `SchoolContentItem` rows matching `^Day [0-9A-L]` before assuming a gap and
   going to build PDF-parsing support that isn't needed. (This tripped up
   an earlier pass of this exact guide - don't repeat it: verify against
   the database, not against which URL field happens to be null.)

---

## Known-unsupported platforms (don't rebuild these from scratch without checking first)

If a new district uses one of these, treat it as a genuinely new integration
decision, not a quick add. **Note the false alarm above: "BigTeams" is NOT
on this list** - it's ArbiterLive branding, already supported.

- **MemberHub** (`<school>.memberhub.com`) — **not a separate platform to
  build**: those hostnames (and `.memberhub.store`) 301 to
  `<name>.givebacks.com`, so a MemberHub PTA link is a Givebacks site under
  its old name. Take the shortname from the redirect target and verify with
  `givebacks.resolve_org` (Thomas Edison -> `edison`; Haddonfield Central,
  Tatem -> `centralschoolpta`, `jftatempta`). Only Givebacks sites that
  actually carry content are worth a job: an org that resolves but has zero
  blocks just warns `givebacks_no_blocks` every run.
- **eBoard** (`<board>.<site>.eboard.com`, Haddonfield High/Middle PTAs) —
  302s to a login servlet on a host with an expired TLS cert; no public
  content. Same verdict as a login-walled Google Site: nothing to scan.
- **Padlet** (`padlet.com/<board>`) — a general-purpose board tool some
  small PTAs use in place of a dedicated platform, confirmed real (Stoy
  Elementary's PTA, Haddon Township). No code in this repo reads it - and
  since Padlet is a generic tool (not school-specific), a scanner for it
  would need to handle arbitrary board layouts, not one consistent shape
  the way Givebacks/PTBoard/Smore do.
- **A login-walled Google Site** (confirmed real: Van Sciver Elementary's
  PTA, `sites.google.com/view/van-sciver-pta` — redirects to a Google
  account login when fetched anonymously). Not a code gap, a genuine
  access gap: there is no public content to scan regardless of platform
  support. Don't spend time trying alternate fetch methods on a page like
  this; confirm it's actually login-gated (redirects to `accounts.google.
  com`) and move on.
## Other source shapes worth knowing

Shapes that are supported but easy to rediscover the hard way.

- **A menu KeyError is the model dropping a "required" field**: `parse_menu_pdf`
  now skips a day with no description instead of failing the whole PDF.
- **A weekly student bulletin as a Google Doc** (`School.bulletin_doc_url`,
  `student_bulletin.scan`, `services/student_bulletin.py`) - Marlton Middle
  rewrites one doc in place. Track the *doc*, found from the school page. The
  doc holds events, club/fee/procedure notes, sports games and house-office
  contacts; sports lines and contacts are regex-parsed, the rest is one Claude
  call, skipped when the text+year hash is unchanged. Vanished rows are deleted,
  an empty parse never prunes.
- **Evesham/Lenape sports and band** need only `athletics_url` set to the
  school's ArbiterLive `/m/team/<id>` (Cherokee 4049, Lenape 12655, Marlton
  Middle 13916) - the existing `athletics_calendar.scan` job is auto-created and
  its calendar feed already includes band.
- **NJ DOE directory CSV** (`services/njdoe_directory.py`, `backend/scripts/import_njdoe_contacts.py`): principal + anti-bullying specialist + homeless liaison per public school, downloaded by hand (the site is Incapsula-walled). Fills the who-to-contact gap for schools with no parseable roster; its emails are often the previous principal's, so one is kept only if it contains the person's surname. Run the script locally; prod gets the rows through `scripts/seed-with-results.sh`.
- **A district calendar that is only a PDF** (`District.calendar_pdf_url`,
  `district_calendar_pdf.scan`, `services/district_calendar_pdf.py`) — Evesham
  publishes no ICS feed, just a one-page "2026-27 District Calendar" PDF linked
  from a page (`/244176_3`). Track the *page*; each run re-finds the PDF link
  (Smart Sites embeds it JSON-escaped in inline script) and reads the file with
  Claude's native PDF support. The scan skips the model call while the file's
  content hash is unchanged. Titles are composed in code from a model-chosen
  kind because `classify_day` lets "in-service"/"conference" beat a delay or
  early dismissal. A revised PDF replaces the old rows wholesale.
- **Google calendars shared free/busy only** answer `basic.ics` with every
  SUMMARY "Busy" (North Brunswick's and New Brunswick's athletics): count the
  titles, not just the events, before wiring one.
- **Lunch vendors seen in Middlesex with no reader**: ISITE School Nutrition
  And Fitness (Perth Amboy, as at West Windsor-Plainsboro) and Metz Culinary's
  Weebly PDFs `menu{e|ms|hs}<MMYY>.pdf` (Monroe's high school; the month is
  only in the link text). Pomptonian's FD MealPlanner needs the owner's
  browser lookup unless a school page links its ids (Woodbridge did).
- **Lunch PDFs are kept for the current month and later** — an unbanded menu
  page lists one PDF per month, and only the latest used to be stored, which
  dropped the rest of the current month as soon as next month's appeared.

---

## Platform notes

Per-district findings, grouped by the CMS or vendor a district runs. Read the
file for the platform you identified in step 2 of "How to actually do a crawl"
(generator meta, URL shapes, and the signal strings), not all of them.

| Platform tell | File |
|---|---|
| Finalsite (`/fs/calendar-manager`, `.fsLocationAddress`, `resources.finalsite.net`) | `docs/platforms/finalsite.md` |
| Edlio CMS or Educational Networks / SchoolSitePro (`/apps/pages\|staff\|events/`, `*.files.edl.io`) | `docs/platforms/edlio-ednet.md` |
| Presence (ex-SharpSchool) or ParentSquare Smart Sites (`smartsites.parentsquare.com`, `#page-content-wrapper`) | `docs/platforms/presence-smart-sites.md` |
| Apptegy (`cmsv2-assets.apptegy.net`) | `docs/platforms/apptegy.md` |
| eSchoolView / LINQ (`*_home.aspx`) | `docs/platforms/eschoolview.md` |
| WordPress (Beaver Builder, TablePress, multisite) | `docs/platforms/wordpress.md` |
| Catapult CMS (`catapultcms`, `/<Section>/<Page>/index.html`) | `docs/platforms/catapult.md` |
| Weebly (`cdn*.editmysite.com`, `/<slug>.html`) | `docs/platforms/weebly.md` |
| SchoolInSites / ConnectSuite (`content.schoolinsites.com`, `content.myconnectsuite.com`) | `docs/platforms/schoolinsites.md` |
| Sterling group, Eastern/Overbrook group (several platforms each) | `docs/platforms/mixed-districts.md` |

A platform not in this table is new: create `docs/platforms/<name>.md` and add a
row here.
