---
name: onboard-district
description: How to add a new school district or school to schoolz - the seed JSON import, town picker, calendar feed discovery, contacts. Load when onboarding, seeding or importing a district or school, or editing files in backend/seed/. Also holds the agent-based crawl workflow. Load the data-sources skill alongside it.
---

# Onboarding a district

**Read `docs/ONBOARDING_CRAWL_GUIDE.md` first** (the procedure; ~800 lines, generic). Per-platform and per-district findings are in `docs/platforms/` - read only the file for the platform you identify, never all of them.

## Workflow: orchestrator plus crawler subagents

The main session orchestrates; the crawling happens in `district-crawler` subagents (`.claude/agents/district-crawler.md`), so page dumps and platform notes stay out of this context.

1. **Scope.** Find the district's schools (NJ DOE directory CSV in `backend/seed/njdoe/`, the district site) and identify the platform from the homepage of each (generator meta, URL shapes, signal strings from the guide). Start `backend/seed/<district>.json` as a skeleton like `merchantville.json`. Check `docs/DATA_GAPS.md`, the open `data-gap` issues and the `onboarded districts` memory so you don't redo a district.
2. **Fan out, capped at 3 at a time.** One `district` crawler for shared data, one `school` crawler per school. Give each the name, URL, platform, the sibling schools, and the platform file to read. Never run more: the scraper runs from the owner's home IP and was CAPTCHA'd by load once. Small districts (1-3 schools): one crawler per school is plenty; sequential is fine.
3. **Merge.** Each returns one JSON block (`seed_fragment`, `findings`, `gaps`, `needs_verification`, `new_platform_notes`). Merge fragments into the seed file yourself; crawlers never write. Treat `inferred` as unconfirmed (leave the field null unless the guide says otherwise) and spot-check two or three `confirmed` values against the page, since subagent reports can be wrong. Resolve conflicts between schools' fragments (shared calendar ids, a shared website_url) by hand.
4. **Import locally and run every job.** Local needs no API key and no `schoolz-api.sh login local` (a device flow only the owner can approve in a browser): import through the local Admin -> Import/export page. Only prod uses a key (`schoolz-api.sh login prod`, approval link on the real site, not localhost). Import through Admin -> Import/export or `POST /admin/config/import`, then run-now each created job one at a time from `schoolz-scheduler-local` (not the API container; see `backend/scheduler/CLAUDE.md`). The guide's "Done means the scan works" section exists because hand-confirmed sources still shipped broken scans. Check `needs_verification` items here. Parser changes need the `content-extraction`/`data-sources` skills.
5. **Town calendars are part of the district, not a later decision.** Check every town in its `towns` list, and the county, for a calendar (the guide's "Town and county calendars"). Write each worthwhile one into `backend/seed/<county>_local_events.json` (shape: `mercer_local_events.json`), dry-run it with `POST /scheduled-jobs/test-fetch` and read every kept and dropped title, and record the rest as skipped in `docs/LOCAL_EVENTS_SOURCES.md`. Burlington and Gloucester's district seeds went to prod while their worthwhile towns sat in that doc as "worth adding" for a week, because nobody wrote them into a seed.
6. **Record.** File each of the `gaps` where it belongs ("Where a gap goes" below). Add `new_platform_notes` to the matching `docs/platforms/` file (or create one and add a row to the guide's table) in the same PR. The seed files are committed.
7. **Prod is a separate, human-approved step.** Stop after local verification and show the owner the summary. Prod import is `scripts/seed-with-results.sh prod <file>` (see "Carrying scan results" below) and the `deploy-schoolz` skill; never a direct DB connection. The same go-ahead covers the town calendars: import `<county>_local_events.json` in the same pass (`scripts/schoolz-api.sh prod POST /admin/config/import <file>`), then run-now the "Local events refresh" job.

## Where a gap goes

Onboarding leaves gaps, and so do scans that break later. Each one goes in one of two places:

- **What a district doesn't publish** (no delayed-opening times, no newsletter, a roster with no titles) is a fact about the source: a line in that district's entry in `docs/DATA_GAPS.md`.
- **Anything someone has to do or check again** (a site no scraper can read, an id the owner has to look up, a dead link, "re-check the feed in January", a page no parser reads yet; a crawler starts such a line with `todo:`) is an issue in the private `sitenaut/schoolz-ops` repo, labelled `data-gap`, one per item. Title it `<District>: <what>`, and say what was tried, what would close it, and when to look again. Look for an open one first: `gh api "repos/sitenaut/schoolz-ops/issues?labels=data-gap&state=open&per_page=100" --jq '.[] | "#\(.number) \(.title)"'`. Open with `gh api -X POST repos/sitenaut/schoolz-ops/issues -f title=... -F body=@<file> -f 'labels[]=data-gap'`. Use `gh api` for all of it: on that repo `gh issue view` and `gh issue edit` fail, and `gh issue list` missed issues opened minutes earlier. Close it with the PR or the check that settled it, and move what stays true into the doc.
- Never label one `triage`: a session hook announces every open `triage` issue as an alert to act on.
- The repo is private, but a child's name still never goes in an issue.

## Import mechanics

The crawl guide says how to *find* each data point; this section is how it gets *in*.

A district is identified by its state and name (`District.state`, NJ when a seed doesn't say). For a non-NJ district put `"state": "PA"` on it, and on any school or newsletter whose district is not in the same file add `"district_state"`; `seed-with-results.sh` passes the seed's state to the results export (one state per seed). School slugs are global: a school whose slug another state's school already has needs a distinct one.

Seed through **Admin → Import/export** (`POST /admin/config/import`) with a JSON file like those in `backend/seed/`: idempotent, admin-only, runs the same `_ensure_*_job` hooks as the forms, identical on local and prod (`scripts/schoolz-api.sh prod POST /admin/config/import <file>`). `IcsFeed.school_slug` (not an id) makes per-school feeds portable. Process fields with no newsletter source (absence method/phone, hours) are typed into the seed from the district's own pages. The `local_events` section (step 5's town calendars) upserts sources into an existing `local_events.refresh` job by name; it never removes one (that would delete its events) and isn't exported, since prod deliberately runs a different source list than local.

### Carrying scan results

Step 4 pays for model extraction locally; a bare seed import makes prod pay again, because every new job's first run starts within ~30s. `scripts/seed-with-results.sh <target> <seed.json>` reads the same export (`services/config_results.py:export_results`) from the local api container, so it needs no local API key (only the local stack up and a prod key), and sends it as `results` in the same import call. Prod's first runs still happen and prove prod can reach each source, but find nothing new to extract.

- **Carried:** newsletter and Givebacks blocks with their items and translations, lunch-menu PDFs, district calendar PDF items, contact-page staff with `School.contact_page_hash`. Each of those scans is gated on that stored state. Scans with no model call are not carried, except the NJ DOE contacts (`state_contacts`): run `python scripts/import_njdoe_contacts.py seed/njdoe/NJPubSchool.csv --apply` in the local api container (`backend/scripts/`; the CSV path is required) before the prod import and they go up with it. That is prod's only route for them; never run the script against prod.
- **`--results-only`** sends the results without the seed, for a district already on prod (contacts imported locally after the seed went up). Sources prod already holds are skipped, so it only adds what's missing.
- **One call, not two.** Importing the seed first and results after loses the race with the first runs.
- **A source that already has results in the target is left alone** (listed in `results_skipped`), so a re-import adds nothing and local never overwrites what prod scanned.
- Each carried job gets one `JobRun` with `triggered_by="imported"` holding the local run's summary. `last_run_at` stays null so the real first run still fires.
- **Not covered:** `hs_announcements` and `hs_activities_site` (their URLs aren't in the seed, so a seed import never starts them; the activities site also calls the model on every run regardless of stored state).
- The results file is never committed; the script builds it in a temp dir.

- **The picker groups by town, not district** (`District.towns`, `lib/towns.ts`) — a family shouldn't need to know their K-8 and high school are two districts. The town list is a type-to-filter dropdown (`FilterSelect`). A town is listed only once it has a tracked elementary school; town copy (header, SEO) counts only listed towns.
- **ArbiterLive ids: search ArbiterLive itself** when a school's site links nothing: `GET https://www.arbiterlive.com/m/search?searchString=<district word>&state=NJ` (server-rendered, results link `/m/team/<id>`; `/m/searchsuggest?q=` is the same as JSON, no state filter). The old `/School/Search` returns nothing, which is why ids used to come from the owner. A listed entity proves nothing: count `services/arbiter.fetch_events` for the season before setting `athletics_url` (Winslow's six elementaries, Lawnside, Waterford: listed, 0 events). Details in the guide's athletics section.
- **Finalsite calendar ids are enumerable** on most sites: `/fs/calendar-manager/events.ics?calendar_ids[]=N` is a public GET, ids are the filter checkboxes' `value`s, `calendars.json` names them. Ids 1-2 are often Finalsite sample calendars, but not everywhere: several seeds' real feeds are id 1 or 2 (Lawrence, Hamilton, Kingsway, Southampton), so check the names before skipping them. Older sites hide the URL behind the subscribe button (see Data sources). A per-school feed repeats every district event **under the same UID**, so `district_calendar_scan` subtracts district-feed UIDs and stores the remainder `scope="school"`.
- **Rotation titles may carry the class order** (`Day 3 ( 3, 4, 1, LL, 7, 8, 5)`) **or a letter** (`Day C`, `C Day`, `C-Day`): every backend reader goes through `services/rotation_day.py` (`parse`; feeds store its `canonical_title`), mirrored by `ROTATION_RE` in `lib/districtItems.ts` and a copy in `mcp_server.py`, so a new spelling goes in all three. A lettered day is stored by its place in the alphabet (`StudentSpecial.rotation_day` is an int).
- **Contacts from the contact page** (`services/contact_page.py`): when a roster has no titled role, one Haiku call reads the school's "Contact Us" page (hand-typed layouts vary; tables flattened row-by-row first), and every person kept must have a name and email verbatim on the page.

Per-source parsing quirks (menus, rosters, calendars, documents) are in the `data-sources` skill.
