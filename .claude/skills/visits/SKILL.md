---
name: visits
description: The schoolz prod visit report - daily outside visits, sources (Facebook, Google, flyer, direct), and which pages (incl. each school page and /local) people opened yesterday and today. Use when the owner asks how many visitors/visits, how we did yesterday or today, what pages were popular, or about /local adoption.
user-invocable: true
---

# Visit report

Run:

```
python3 .claude/skills/visits/report.py        # last 10 days; pass a number for more
```

It calls `GET /page-views` on prod through `scripts/schoolz-api.sh`. A 403 means the saved key lacks `analytics.view`: run `bash scripts/schoolz-api.sh login prod` in the background and give the owner the approval link, asking them to tick `analytics.view` plus whatever the current key already has (`GET /auth/me` lists it) - the new key replaces the saved one.

## How to report

Lead with the number asked for, then a short table. Keep it brief; the owner usually wants counts, not commentary.

- **Outside visits** (everything but sources `team` and `crawler`) are the headline. `team` is a browser flagged as the team's own (a staff sign-in, or `?internal=1` once on any URL); mention it once, separately. A team member who never signed in or used the flag on a device counts as outside.
- **Crawlers are a number, never a guess.** `crawler` is a load the browser classified as a crawler or automated browser when it was counted (`frontend/src/lib/prerenderReady.ts:isCrawlerLoad`; the rules are listed there). Report it as its own count beside the outside count, and never call an outside visit "probably a crawler": the classification already happened, and outside visits are what it judged to be people. If outside visits look automated (one direct visit to each of many pages, overnight), check Faro's `browser_userAgent` for that day (`observability` skill) before saying anything. If they are a crawler, the fix is a new rule in `isCrawlerLoad` so they're labelled from then on, and the report states as fact how many outside visits it accounts for until the rule ships. Before the label existed, a recognised crawler was dropped, not counted, so the report shows `-` for those days rather than a 0.
- `self` (older rows: `internal`) is a session that started from one of our own pages, usually a link opened in a new tab. Those are real visitors and count as outside. Before the `team` label shipped, the team's browsing was mixed into the outside sources and can't be separated out.
- `schoolz` and `localz` as a source mean the visit came from our other site by a link or an old address (`frontend/src/lib/sites.ts`). Real visitors, counted as outside, but often the same person as a visit on the other site: say so rather than adding the two up.
- **Visits, not people.** `page_visits` stores one counter per day/path/source and nothing per visitor (the `/chcomms` promise), so it can't count people. A visit is counted once per page per browser session.
- **Crawlers inflate "direct" before Oct 22 2026.** Crawlers that run JavaScript (Meta's `meta-externalagent`, `ExaSearchBot`) were counted as direct visits until #425 (live ~11 PM Oct 21) skipped them: on Oct 21, ~80 of 126 outside visits were crawlers, landing on `/calendar`, `/lunch`, `/start`, `/directory`, `/privacy`, `/contact` and `/chcomms`. Treat an earlier jump in direct visits to those pages as likely crawler traffic. Faro's `page_view` events carry `browser_userAgent` (`observability` skill), but Faro skips every load `isCrawlerLoad` flags, so what it shows is only what got past the rules.
- **One crawler is in "direct" on Nov 3-4 2026**, before `isStaleLinuxChrome` labelled it (live 8:20 AM Nov 4): desktop Linux Chrome 145/147 (a bundled automation Chromium), a fresh session for every page, a page every 4-15 seconds in overnight bursts. Verified in Faro, it was exactly 20 visits on Nov 3 (all of that day's school-page visits) and 26 on Nov 4 (16 pages overnight, then 10 Localz listings at 7:08 AM), and no Linux desktop page view reached Faro between 7:11 AM and the label going live. Those counts are final: subtract them without checking Faro again.
- **Another crawler is in "direct" on Dec 22-23 2026**, before `isOddWindowLinuxChrome` labelled it: a current desktop Linux Chrome (159) with a 1919x992 window and a new session for every page, about 24,500 pages between 1 PM Dec 22 and 1 AM Dec 23. Verified in Faro. It is nearly all of Dec 22's 12,464 outside visits and Dec 23's first 666, in the Localz and budget pages too. Leave both days out of any total or average, and say so.
- **Days are Eastern calendar days**, with no hours. "Last 24 hours" or "last few hours" can only be answered as today + part of yesterday, or as the change since an earlier check in the same conversation.
- Compare with the same weekday last week; weekends and Facebook posts swing it a lot.
- **School pages** (`/schools/<slug>`), `/local` and `/directory` are counted only from Oct 20 2026, ~5pm; before that they were dropped. Nine other pages (`/`, `/start`, `/schools`, `/calendar`, `/lunch`, `/chcomms`, `/survey`, `/contact`, `/privacy`) go back further. Class pages and anything else are not counted.
- **Budget pages** (`/budgets`, and `/budgets/<slug>` per state district, tracked by schoolz or not) are counted only from the deploy of the change that added them (Oct 28 2026). Earlier visits are only in GA4 and Faro RUM, where a budget page's `route` was the raw path until then and is `/budgets/:slug` (with `budget_slug`) after.
- **Summer camps** have their own section at the end of the report: visits to the camps page (counted as `/localz/camps`, the name it kept when it moved to `campz.sitenaut.com`), visits that opened a camp's own page, and reminders. Camp listings share one row (`/localz/r/:camp`), counted apart from the other Localz listings (`/localz/r/:id`) only from the day the report prints ("counted from"); before it a camp counted as `/localz/r/:id`. A camp is any listing on the camps page, with details or not. A listing counts once per browser session per kind, so "opened a camp" is visits that opened at least one camp, not how many camps were opened, and never which. Reminders are the number set right now per camp (`GET /camps/reminder-counts`), not a history, and never whose: don't ask who set one. A tap on a camp's registration or website link is not counted.
- **Localz** (`/localz`, `/localz/<category>`, `/localz/providers`, and every listing as one `/localz/r/:id` row) is counted only from the deploy of the change that added it; GA never loads there by design, so its earlier history is only in Faro RUM (`event_name="page_view"`, `event_data_route`, through Loki; see the `observability` skill). RUM saw a one-day burst of ~620 listing views on Oct 17 2026, the same day as a bot spike, probably crawler traffic (not verified).

## People, and history before the counter

Only GA4 counts people (cookie-based users), and it undercounts heavily (ad blockers, opt-out, deferred load) and trails 24-48h. It also has school-page and `/local` history from before the counter. Pulling it needs a prod-secrets approval: the query goes through Grafana's `schoolz-ga` Infinity datasource with `GRAFANA_URL`/`GRAFANA_TOKEN` (see the `observability` skill); the GA property id is read from a live schoolz dashboard, never written down. Treat GA as a floor and compare trends, not totals.
