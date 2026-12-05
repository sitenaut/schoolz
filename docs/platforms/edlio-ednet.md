# Edlio CMS and Educational Networks / SchoolSitePro

Haddon Heights, Medford Township, Medford Lakes, Mount Ephraim, Runnemede. Same family: `/apps/pages|staff|events|news/`, client-rendered page content, names-and-titles-only rosters.

Per-district notes moved out of `docs/ONBOARDING_CRAWL_GUIDE.md` so a crawler loads only the platform it is looking at. Same rules: when you confirm a new shape, add it here in the same PR.

- **Educational Networks / SchoolSitePro (Haddon Heights; Barrington is the same
  CMS)** — `backend/seed/haddon_heights.json`. Recognizable by the generator
  meta "Educational Networks / SchoolSitePro" and `/apps/...` URLs (`/apps/staff/`,
  `/apps/events/`, `/apps/bell_schedules/`, `/apps/news/`). Not Finalsite, so
  `school_info.scan` finds no `.fsLocationAddress` and warns
  `school_info_missing_fields` — type address/phone/hours into the seed (the
  footer `.enf-address`/`.enf-phone` has them). Per-school sites are
  subdomains of the district domain. **Staff**: `/apps/staff/` is one
  `.staff-category` per department, each card a name (`dt`) and optional title
  (`dd`); profile pages are email *forms*, so the roster
  (`staff_roster._parse_ednet_page`, plain httpx, tried before the Finalsite
  paths) has no emails or phones. Published emails live only on hand-typed
  pages (Haddon Heights's "Nurse Information"). **Calendars**: the public
  `/servlet/ICalServlet?id=N` feeds (ids are enumerable, ~0-12) return 0 events
  without a browser User-Agent on per-school subdomains — use the `www` host.
  An empty school feed (the high school's) is real, not broken. **Bell
  schedules** at `/apps/bell_schedules/` list Full day / Half day / Two-hour
  delay per audience. Haddon Heights's Jr/Sr High varies by weekday (Wed/Thu
  are 4-block days) and `bell_periods` holds only one `regular`, so only
  Mon/Tue/Fri is stored. **Newsletters**: each school's `/apps/news/` page
  posts issue links; Glenview's are Smore (tracked as `smore_archive` on that
  page), Atlantic's are Canva links (nothing to scan). **Lunch** is SchoolCafé
  (Nutri-Serve; ISD shortname via `GetISDByShortName`), but Glenview and
  Seventh publish breakfast only there — no lunch entrées, so no lunch card.
  Parent absence reporting is only "call, or email the school's administrative
  assistant" (Family Handbook), so the seed sets `absence_method: phone`
  with that instruction rather than a guessed address.

- **Medford Township (Edlio CMS, `*.medford.k12.nj.us`)** — 5 elementaries,
  Haines 6th Grade Center, Memorial Middle; `backend/seed/medford.json`. Its
  high school is Shawnee (Lenape Regional), so the Lenape district's `towns`
  now lists all its sending towns (Evesham, Medford, Medford Lakes, Mount
  Laurel, Shamong, Southampton, Tabernacle, Woodland) in
  `evesham_lenape.json`; towns are per district, so a Medford family sees all
  four Lenape schools, not just Shawnee. Medford Lakes is a separate K-8
  district, not yet onboarded.
  - **Platform tell**: generator meta "Edlio CMS", `/apps/pages|staff|events|news/`,
    files on `*.files.edl.io`, emails as Cloudflare `data-cfemail`.
  - **Calendar**: `/apps/events/ical/?id=N` on the district host (0 = district,
    1-7 = schools; school feeds repeat the district events, which
    `district_calendar_scan` subtracts). The `/apps/events/` HTML 403s and
    `/servlet/ICalServlet` is the older ednet pattern, not this one.
  - **Staff**: `staff_roster._parse_edlio_page` (`li.staff`, names + titles only;
    the email link is a form). Chained after the ednet parser.
  - **School info**: `school_info._parse_edlio_footer` (`.footer-info-block`
    address/phone). Headers are text-only, so there is no logo to find.
  - **Transportation**: `transportation_url` is any page of the department;
    `parse_edlio_transportation` finds Staff and Guidelines from its menu by
    link text. The guidelines page's sections are collapsible blocks, not
    headings. No late-bus or delay pages exist, so the scan only requires a phone.
  - **Rotation ("What Day is It?")**: the district home page links a Drive PDF of
    monthly A-D grids for the elementary schools. The link is injected
    client-side (invisible to plain GET) and its file id changes when the sheet
    is replaced, so `documents.scan` renders the district home page, matches the
    link text (`letter_day_schedule`), and attaches it to every elementary
    school (`discover_district_letter_days`, cached 6h; only what a run found
    stays current). Linked, not parsed: lettered days are read only from
    calendar feed titles (`services/rotation_day.py`), not from a PDF grid,
    same gap as Hillside.
  - **Lunch**: SchoolCafé `MedfordTownshipSDNutriServeMETZ`; "6th" now
    normalizes to "sixth" so Haines matches (7/7).
  - **Hours** come from one District "School Hours" page in three groups
    (Haines+Memorial, Cranberry Pines+Taunton Forge, Allen+Kirby's Mill+
    Chairville), typed into the seed. **Absence** is a per-school phone line
    plus an email for four schools; the Haines address resolved to
    `memorialattendance@`, which may be shared.

- **Medford Lakes (Edlio CMS, one shared site `www.medford-lakes.k12.nj.us`)** —
  Nokomis (PreK-2) and Neeta (3-8), seed `backend/seed/medford_lakes.json`.
  - **One website for both schools**: both School rows carry the district URL,
    so every per-school scan reads the same pages. `school_info.scan` can't
    parse that footer (it lists both schools' addresses, `_parse_edlio_footer`
    wants one); since the schools share a `website_url` it only fills blanks
    and doesn't warn. Address, phone and hours are typed into
    the seed, and `ensure_location` still geocodes them for weather. No logo is found either.
  - **Calendar**: Edlio's iCal servlet, `/servlet/ICalServlet?id=0` (not
    `/apps/events/ical/` like Medford Township). One district feed, ~80 items.
  - **Pages are client-rendered**: `/apps/pages/...` content only exists after
    JS runs, so fetch with `wait_for_selector="#pageContentWrapper"`.
    `school_documents._find_doc_file_anchors` scopes to that container the
    way it does Finalsite's `#fsPageContent`.
  - **Documents**: the nav's "Policy, Procedure and Handbook" is a folder of
    board policies, so a "polic*" nav label without parent/student/family is
    not treated as a handbook. "District Calendars" is a *hub*: its district
    calendar and trimester PDFs are skipped and only the "2026-2027 6 Day
    Cycle Calendar" is kept, as a `letter_day_schedule` (the `N day cycle`
    pattern). The bell-schedule page lists both schools' PDFs; the scan keeps
    only each school's own (`keep_own_school_bell_schedules`) and they are
    still 2025-26, the latest published. Their periods are typed into the
    seed as `bell_periods`, with `delayed_opening_time` from the same PDFs.
    "My Food Days" is kept as a `lunch_ordering` document (see Gaps).
  - **The 6-day cycle is parsed** by `services/cycle_calendar.py` (pdfplumber
    word coordinates; see its docstring for the grid geometry) through the
    existing `hs_rotation.scan` job: when `District.hs_rotation_url` ends in
    `.pdf` it parses a cycle sheet instead. The sheet is *discovered* on every run
    (the district site's "District Calendars" hub, newest academic year wins,
    `pick_cycle_pdf`); the configured PDF is only the fallback if the site can't
    be read, because last year's PDF stays online and never 404s. Items are
    `Day N` rows (source `rotation_pdf`) for every school type
    in the district; X cells are closed days. A broken 1..N sequence records a
    `cycle_sequence_break` parse issue.
  - **Both schools share one roster page**, each listing the other's staff
    with the sibling school in the title. `staff_roster_scan` drops those
    (`drop_sibling_school_staff`) for schools sharing a `website_url`.
  - **NJ DOE contacts**: the state CSV is kept at `backend/seed/njdoe/` and
    `backend/scripts/import_njdoe_contacts.py` copies a state principal email onto the
    matching roster principal only when it contains the person's surname. Only
    one real email (the principal's) was obtainable this way.
  - **Absence** is prompt #2 on each school's main number, voicemail from
    4:00 PM the evening before until 8:30 (Neeta) / 8:40 (Nokomis).
  - **Gaps**: lunch is My Food Days (Blazor app behind a parent login, no public
    menu API, so only the link is kept; no SchoolCafé); newsletters are Constant Contact (`conta.cc`) links with no
    archive page; staff directory has names and titles only (no emails but the
    principal's); no transportation page; Lenape's
    seed already lists Medford Lakes as a sending town.

- **Mount Ephraim (Edlio CMS, `www.mtephraimschools.com` + a subdomain per
  school)** — Mary Bray (PreK-2/elementary) and Raymond W. Kershaw (middle),
  K-8; grades 9-12 go to Audubon HS, so `audubon_barrington.json` lists
  "Mount Ephraim" in Audubon's `towns`. Seed `backend/seed/mt_ephraim.json`.
  - **Calendar**: `/apps/events/ical/?id=N` on the district host, as at Medford
    Township: 0 = district (only 3 items), 1 = Mary Bray, 2 = Kershaw
    (`school_slug` feeds, ~240 and ~120 items).
  - **Lunch**: SchoolCafé `MOUNTEPHRAIMPSNUTRISERVE` (the obvious `...SD...`
    guesses are empty). Its two sites are both typed "Elementary", so
    `match_school` gained a last-resort match on name tokens minus level words
    and middle initials ("Raymond W. Kershaw Middle" = "Raymond Kershaw
    Elementary"). The food page's own menus are Drive PDFs, not used.
  - **Per-school websites**: each school has its own Edlio subdomain
    (`mbe.`/`rkm.`), so `school_info`, staff and documents scans work as for
    Medford Township (staff 25-47 per school, names and titles only).
  - **Gaps**: bell times (the Mary Bray schedule is a Google Sheet that needs a
    sign-in; none published for Kershaw), absence method (Red Rover is the
    staff tool; nothing public for parents), no newsletters, no logos,
    transportation. Kershaw's footer prints its ZIP as `8059`;
    `school_info.scan` restores the leading zero (`restore_zip_zero`).

- **Runnemede Public School District** (3 schools: Bingham and Downing PreK/K-3,
  Volz PreK-8 tracked as `middle`; one Educational Networks / SchoolSitePro site,
  `runnemedeschools.org`) - `backend/seed/runnemede.json`. Its high school is
  Triton (Black Horse Pike Regional), a separate district, not onboarded.
  - **Crawl method that found things**: render every `/apps/pages/` link from the
    home page and *both school menus* through the scraper and list `iframe[src]`
    as well as anchors. The plain home page has a school's sub-menu in static
    HTML, but page *content* is client-rendered (`#pageContentWrapper`).
  - **School `website_url` is the school's own page** (`/apps/pages/index.jsp?
    uREC_ID=<id>&type=d`; Bingham and Downing share one), not the district root:
    its menu carries Handbooks / Pre-K Handbook / a bell-schedule link that the
    root nav lacks. `school_documents.discover_from_website` and
    `staff_roster._fetch_ednet_roster` therefore resolve links/`/apps/staff/`
    against the origin when the URL has a query. `school_info.scan` finds no
    school footer (it warns for Volz; Bingham and Downing share a URL, so it
    only fills blanks there); address/phone/hours are typed in from the district
    Contact page, and the scan still geocodes.
  - **Roster is district-wide** (`/apps/staff/`, ~128 people, titles only, no
    emails), so every school shows everyone. Each school also has its own
    hand-typed "<School> - Staff Directories" page (`uREC_ID=622246/7/8`,
    server-rendered, same `.staff-categoryStaffMember` markup) linked from
    Parent Resources / Teachers & Staff Websites, *not* from the school menu.
    Per-school rosters would need `staff_directory_url` to read this markup
    (it reads documents, JSON feeds and Finalsite directories) - not built.
  - **Calendars**: `/servlet/ICalServlet?id=0` is only a stock US-holiday feed
    (Tax Day, Cinco de Mayo) - **not wired**. The detailed calendars are
    **embedded Google Calendars** (`iframe src=...calendar/embed?src=<id>`): one
    shared by Bingham & Downing on their school page (district-scoped feed with
    `school_types: ["elementary"]`, so it shows on both and not Volz) and Volz's
    own on its "Calendar" sub-page (`school_slug: volz`); fetched as public iCal,
    ~5k events incl. history. The district's printed calendar is a one-page PDF on
    a Google Drive link in the nav; a Drive `uc?export=download&id=<fileId>` URL
    serves the bytes anonymously and `district_calendar_pdf.fetch_pdf` accepts a
    URL that is itself the PDF, so it is `District.calendar_pdf_url`. **Next year
    the nav link has a new file id** - re-copy it. The Buildings & Grounds page
    embeds a facilities-use calendar (building rentals, not wired).
  - **Lunch**: no SchoolCafé match; one district-wide monthly PDF on
    `/apps/pages/index.jsp?uREC_ID=619036` named `OCTOBER  2026  Menu.pdf`
    (double spaces, `%20%20` in the href, site-relative, newer files carry
    `?rnd=`). `_MONTH_YEAR_RE` tolerates `%20`/whitespace, and discovery accepts
    `.pdf?query` hrefs and joins relative ones to the page URL.
  - **Hours**: Bingham/Downing's page has K-3 and Pre-K hours, a 90-minute delay
    (doors 9:45-10:00, late after 10:00) and early dismissal (K-3 12:45, Pre-K
    12:20-12:30); flat fields use K-3. Volz's are on its own "School Hours &
    Directions" sub-page (4-8: 7:45-2:15, "One Session" until 12:00, preschool
    8:30-2:30 / 12:15) and its period table is a Google Slides deck (found by
    `documents.scan` as `bell_schedule`; `/export/txt` gives text with the slide
    titles detached from their blocks - tell delay / early / full day apart by
    the times): `bell_periods` regular, early_dismissal, delayed_opening
    (delay starts 9:15). Bingham/Downing publish no period table.
  - **Before & after care** (the seed's `sacc` block, a `SaccProgram` row): one district PDF on
    `/apps/pages/index.jsp?uREC_ID=619032` (file name changes yearly - the page
    is tracked as `handbook_url`). Hours differ by school (Volz AM ends 7:45),
    entrances differ, one district phone, fees and late-pickup charges. Fees go
    into `closures_notes` (no field for them). No before/after care on weather
    delay or early-dismissal days. Per-school site phones are not published.
  - **Documents**: Volz publishes Student, AI and Preschool handbooks (Google Docs) and
    Bingham/Downing a Pre-K handbook PDF; all found from the school pages.
  - **Absence**: phone, "press 1 and leave a message", per-school lines.
  - **Gaps**: Bingham/Downing newsletters are monthly Google Slides decks on a
    per-year page ("Newsletters 25 - 26"), which nothing scans; no ArbiterLive
    (Volz's sports schedules/locations are Google Docs, the games come through
    its calendar); PTA is Facebook-only (officer list is 2023-24); no
    transportation page; Pre-K / preschool hours aren't stored (one set of flat
    times per school); no Bingham/Downing bell periods.

- **Woodbury City (Educational Networks / DistrictSitePro)** — Evergreen, Walnut,
  West End, Jr-Sr High; `backend/seed/woodbury.json`. Generator meta reads
  "DistrictSitePro", same `/apps/` family; schools are `evergreen.`, `walnut.`,
  `westend.`, `hs.woodburysch.com`, district `www`.
  - **Calendars**: the homepage embeds one Google Calendar iframe listing the
    district calendar, four school calendars and an assessment calendar (names
    in each `basic.ics` `X-WR-CALNAME`; all public, full year). Wired those, not
    `/servlet/ICalServlet?id=N`: on `www` id 0 is a reworded subset of the Google
    district calendar and ids 2-5 (Jr-Sr High, West End, Evergreen, Walnut) are
    copies of it. School subdomains return 0 events.
  - **Cross links**: school navs pull district pages through
    `/apps/cross.jsp?wREC_ID=7844&crossPath=...`; resolve the target on `www`.
  - **Handbooks** are Drive files, a Google Doc (`/document/d/<id>/export?format=txt`
    works with plain curl), or a plain PDF under `/pdf/`; they are the only source
    of elementary hours and the absence policy. Walnut's is image-only.
  - **Bell schedule**: only the Jr-Sr High has one (three tables, Jr and Sr lunch
    splits stored as separate rows); the elementaries' page exists but is empty.
  - **Lunch**: SchoolCafé `WOODBURYCITYPSNUTRISERVE`; the high school is listed
    there as "Woodbury High School" and still matches (4/4).
  - **Athletics**: the Colonial Conference link is now an Arbiter shell. The real
    ArbiterLive link is only inside the athletics page body; stored as
    `arbiterlive.com/School/Calendar/<id>` (the bare `/School/<id>` is now read too).
  - A plain GET of a school subdomain once returned a sibling school's page;
    retry before trusting it.

- **Brooklawn** — `backend/seed/brooklawn.json`. Single-school district: district and school share one ednet site. `/servlet/ICalServlet?id=0` (old servlet pattern, needs a browser User-Agent) carries the sports games as ordinary events. Hours, the absence line and the sports list are only in the handbook Google Doc (`/export?format=txt`). ArbiterLive `/m/searchsuggest?q=<name>` returns entity ids; an entity can exist with no schedules.

## Mount Holly and Burlington City (found onboarding)

- **A `www` host can serve another district's site.** `www.burlington-nj.net` returned Mount Holly's pages; compare the page title to the district and use the apex.
- **Newsletters:** a pinned `/apps/news/show_news.jsp?REC_ID=N` item holds the one current Smore link and is edited in place; track the item as `smore_archive`.
- **Lunch without SchoolCafé:** per-school monthly PDFs on one pinned news item under a fixed `/ourpages/auto/<date>/<id>/` path; only the filename month changes.
- **Calendars:** `/servlet/ICalServlet?id=N` needs a browser User-Agent; id 0 is the district, and school ids may repeat the district's events (Burlington City) or only add a few.
- **Bulletin board** (`/apps/bbmessages/show_bbm.jsp?REC_ID=N`) is where calendar, bell-schedule and handbook PDFs live.
- **Logo** is predictably `/_MASTER/common_pics/header_logo.png` on a school subdomain, and these footers aren't read by `school_info.scan`.


## Rancocas Valley (found onboarding)

- One site for district and school (`rvrhs.com`, no subdomain). The Calendar page links only stale 2020-2023 PDFs; the current calendar and handbook are on a publications page (`/apps/publications/index.jsp?parentREC_ID=219`). The ICS (`ICalServlet?id=0`) carries the closures, so no calendar PDF is wired.
- `/apps/bell_schedules/` can exist and say "No Bell Schedule found": an empty app is not a source.
- The `.enf-address` footer can hold the street and town as one text node broken by a newline; `school_info` collapses whitespace inside each part.
- An old league site link (`burlingtoncountyscholasticleague.org/public/genie/...`) now redirects to Arbiter's marketing page; use the school's own arbiterlive.com link.

## Winslow and Camden County Technical (found onboarding)

- Each school can be its own host (`school1.winslow-schools.com`, `gloucester.ccts.org`) with its own `/servlet/ICalServlet?id=0`; some schools have none (Winslow Schools 2 and 3). A district feed can carry one school level's rotation ("SPECIAL AREA ROTATION DAY N") for every school: skip it there with `skip_title_prefixes`.
- An `/apps/pages/index.jsp?uREC_ID=<n>&type=d` page is server-rendered, but its content sits in `#pageContentWrapper`, not Edlio's `#content_main` (an earlier note here said it needed JavaScript; it doesn't). `transportation._discover` tells the two apart by that container and reads Educational Networks with `parse_department_page`; the department's left menu (`#pageAsideWrapper`) links a Staff page (`.staff-categoryStaffMember` table rows with emails, or photo cards without) and a Regulations page.
- A district calendar PDF with two list columns between two grid columns (CCTS's `District_Calendar.pdf`) defeats `layout_text_by_month`, and the whole-page read can move a right-column entry into the left-column month. Check its closures against the page.
- `school_info.scan` reads an ednet footer only when its `.enf-address` links `/apps/maps` (`_parse_edlio_footer`); these don't, so address and phone stay typed in the seed (warns `school_info_missing_fields` every run).

## Delanco (found onboarding)

- One shared site (`www.delanco.com`, title verified), each school a `/apps/pages/index.jsp?uREC_ID=<n>` page like Runnemede's; the footer is the district's, so `school_info.scan` warns and the seed's addresses stand.
- The district calendar is a one-page Google Sheets PDF in an `<object>` plus a plain href on a Parent Resources sub-page (`pREC_ID=1146346`); `ICalServlet?id=0` is stock RRULE holidays plus a few events, so it is not wired.
- `/apps/staff/` is district-wide (51 people, "Elementary School Teachers" and "Middle School Teachers" categories, no emails), so both schools get the whole list.
- ArbiterLive search matches entity names, not towns: "Delanco" finds nothing, "Walnut Street" finds 24664 ("Walnut Street Elementary School", really the middle school's games) and an empty duplicate 113506.

## Deptford (found onboarding)

- Schools on their own hosts like Winslow; page content is client-rendered (`#pageContentWrapper` is empty on a plain GET), though an inline `docPathsList.push([...])` still names attached PDFs.
- `/apps/staff/` can be a table whose rows have no profile link (name in `td[data-label^='Name'] span`); `_parse_ednet_page` keys those on name and title.
- `/apps/bell_schedules/` rows are divs (`.col1`-`.col4`), not a `<table>`, and their year labels can lag the times.
- On `www`, per-school `ICalServlet` ids can all be copies of the district feed; a school's own events are on its host's id 0.


## Logan and Mantua (found onboarding)

- A district can answer on two domains with identical pages (`logantownshipschools.org`, `logan.k12.nj.us`). On `www` the per-school `ICalServlet` ids can be named but empty while each school host's id 0 is a byte-identical copy of the district feed: wire the district feed once, with `school_title_prefixes` for its building prefixes.
- A district can instead embed one Google calendar per building on every host (Mantua: district plus three schools, prefixed `DIST:`, `CC:`, `JMT:`, `SS - `), distinct rather than copies: wire each per `school_slug`. Those calendars can go back to 2010; the scan stores 120 days back. The `www` servlet there is a current-year union missing one school.
- An embedded Google calendar can be free/busy-only (every event "Busy"): check summaries before wiring.
- A newsletter page can link Smore issues only through SchoolMessenger tracker URLs that 302 to `app.smore.com/n/<code>`, beside an empty leftover anchor holding an old literal Smore href: `smore_archive` would pick the stale one (Mantua's Sewell).
- `/apps/staff/` can be filtered with `?excludeStaffCatREC_IDs=` (JMT hides Pre-K categories); the plain path lists everyone.
- A school's Attendance page can be an older letter contradicting the dated handbook; prefer the handbook.

## Hudson County (Weehawken, North Bergen, West New York, Union City, Jersey City)

- **Four calendar shapes, one platform.** The district feed is always `www/apps/events/ical/?id=0`; what the school hosts' feeds are differs by district, so compare UIDs and titles before wiring:
  - Weehawken: every school host's feed repeats the district feed, with the building as a title prefix ("DWS ", "TRS ", "WHS "). Wire the district feed once with `school_title_prefixes`.
  - North Bergen: each school host's `id=0` is a level-filtered copy (own UIDs, no prefixes): the elementary hosts drop the high school's events, the junior high drops the "PreK-6 Only" ones. The district feed is wired with `skip_title_prefixes` for level-only titles and each school host with `school_slug`, because `school_types_from_title` reads "PreK-6" as including middle (grade 6 overlaps 6-8), wrong for a 7-8 junior high.
  - West New York: `www ?id=1..9` are the buildings' own hand-kept calendars (the same events as each host's `id=0`, UIDs differing only by host; ids past the last school repeat id 0). They restate the district's closures in other words ("SCHOOL CLOSED", "No School-Election Day", "1:27 DISMISSAL"), which the same-day, same-title check can't subtract, so each is trimmed with `skip_title_prefixes`. Map ids to buildings by matching a school homepage's event `REC_ID`s to feed UIDs; `X-WR-CALNAME` can keep a school's old name.
  - Union City: every `www` id and every host's `id=0/1` is a verbatim copy of the district feed. Wire `id=0` once.
  - Jersey City: each host's `id=0` is the school's own hand-kept calendar (`www ?id=N` mirrors it), but most are empty apart from one district event pushed to every calendar (a 2025-12-09 "Caucus Meeting"): a feed whose only event is that is empty. Busy ones restate closures in their own words, sometimes as timed events or stretched RRULEs ("Thanksgiving Holiday - No School" Thursday to Sunday), and one carried staff birthdays as yearly RRULEs ("Happy Birthday Ms. ..."): skip those so staff names stay out.
- Weehawken's feed carries yearly stock observances (Groundhog Day, Leif Erikson Day) as RRULEs that the scan expands; `skip_title_prefixes` drops them.
- Newer templates wrap page content in `<main id="content_main">` (not `#pageContentWrapper`): unscoped, a bell-schedule page that is an HTML table stored every Google Doc, Form and HIB PDF in the dropdown nav as a bell schedule.
- A nav dropdown's own toggle can be a same-text link with `href="javascript:;"` ahead of the real one ("Staff Directory", "Schools").
- One district handbooks page can list every building's handbook, told apart only by link text ("NBHS Student Handbook", "NJSJHS Handbook"); the documents scan now titles each by its link text and narrows handbooks to the school's own, like bell schedules.
- Lunch: North Bergen and West New York are on Health-e Pro (site list at `menus.healthepro.com/api/organizations/<org>/sites/list`, one site per building); Union City and Hoboken on Nutrislice; Weehawken on FD MealPlanner (location ids need the browser lookup). A Nutrislice slug can keep a school's old name (Union City's `jose-marti-freshman-academy`).
- Hudson's league genie links (`hcial.org/public/genie/...`) redirect to Arbiter's marketing page; the real ArbiterLive link is on the district Athletic Department page or found by ArbiterLive search. Elementary ArbiterLive entities found by a school's own name (search "Albio", "Number Five", "Menendez") hold no games.
- A district "School Directory" page (North Bergen `uREC_ID=1211874`) can list every school's attendance line.
- Jersey City's hosts link the footer address to `/apps/maps/` (trailing slash; now read), and their first header image is the template's 404 `/pics/falcons.png` (a new logo is now stored only if it loads). ArbiterLive finds Jersey City schools only by building name ("Conwell", "Wakeman"), and middle schools sometimes only by the NJ DOE name ("MIDDLE SCHOOL # 4").
- A school's bell app can hold a placeholder or partial table (two "Schedule 1" tables with periods 1-2; a PreK-2 morning only): seed only one that runs to dismissal. High-school half-day tables drop periods rather than renumber (1, 2, 3, 8).
- Jersey City's district hours and absence rule live only in the Code of Conduct (a Drive PDF): PreK-8 8:30-2:45, call the school the morning of an absence. Its lunch is one district PDF a month whose name is opaque (the month is only in the link text), so nothing reads it.
- Middlesex (2026-11): Cranbury's feed carries a six-day letter cycle as all-day "Day A".."Day F" events (read by `rotation_day`); Milltown's district `www` feed was abandoned in 2021-22 while each school host's `id=0` feed is live (titles can start with a space). FD MealPlanner white-label pages (`<district>.fdmealplanner.com/MENUS`) link `www.fdmealplanner.com/#menu/mp/<shortname>`; location ids appear only after picking the org in a browser.
