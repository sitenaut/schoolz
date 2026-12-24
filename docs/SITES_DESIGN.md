# Separate sites, one account - design

> **Status:** approved, being built one step at a time ("Order of work").
> Replaces "a memorable door, not a second origin" in `docs/LOCALZ_DESIGN.md`
> ("Routing and the shell").

Localz, Campz, Eventz and Gradez each get their own address, name, menu and
visit report. People keep one account. Each site has its own sign-in, which
works only for that site's features.

| Site | Address | Today | Sign-in used for |
|---|---|---|---|
| schoolz | `schoolz.sitenaut.com` | the main site | the account itself, My family, admin |
| Localz | `localz.sitenaut.com` | there | saved answers, a provider's own listings |
| Campz | `campz.sitenaut.com` | there | camp reminders |
| Eventz | `eventz.sitenaut.com` | `/local` | nothing: it has no Sign in button |
| Gradez | `gradez.sitenaut.com` | `/gradez` | everything on it |

## What stays shared

One repo, frontend build, web app on Fly, API and database. The address
decides which site the page shows. Separate apps would each have to rebuild
translations, sign-in, crawler pages, the theme and the assistant.

So this separates **sign-ins, brands and audiences**. It does not separate
data: a bug in the API itself could still reach all of it.

## Signing in

### What a person sees

1. On Campz they press **Remind me**, then **Continue with schoolz**.
2. schoolz opens. If they aren't signed in there, they sign in as usual.
3. schoolz asks "Continue to Campz as j***@example.com?" They press Continue.
4. They are back on the same camp, signed in.

It happens once per site on each device. There is always a button to press,
so no site signs anyone in without them knowing.

### How it works

The steps follow the standard OAuth authorization-code flow with PKCE:

1. The site makes a random `verifier` and `state`, keeps both and the page to
   return to in its own `sessionStorage`, and opens
   `schoolz.sitenaut.com/continue?site=campz&challenge=...&state=...`.
2. Continue calls `POST /site-sessions/authorize` with the person's schoolz
   sign-in. The API stores the hash of a one-time code, good for 60 seconds.
3. schoolz sends the browser to `<site>/signed-in#code=...&state=...`. The
   address comes from a fixed list in the API, never from the request. The
   code is in the `#` part, so it never reaches a server log.
4. The site checks `state` and calls `POST /site-sessions/token` with the
   code and `verifier`. It gets back a site key (`szs_...`), used as its
   bearer token. Only the key's SHA-256 is stored.

Only schoolz talks to Supabase, so Google sign-in, passwords and allowed
redirect addresses don't change.

### What each site key can do

Same pattern as `CAPTURE_KEY_ROUTES` and `FAMILY_KEY_ROUTES` in
`backend/auth.py`: a fixed list of routes per site, checked before the key is
looked up. Everything else that needs a sign-in answers 403, and public
routes answer as for an anonymous visitor.

| Site | Routes |
|---|---|
| All | `GET /site-sessions/self` (masked email, language, whether staff), `POST /site-sessions/self/revoke` |
| Localz | `/me/saved-answers*`, `/provider-portal/*`, and `/camps/reminders*` until step 3 |
| Campz | `/camps/reminders*` |
| Gradez | `GET /students`, `/students/{id}/bucket3/*`, `/students/{id}/specials`, `/course-preferences*`, the To do length setting |

A site key never carries admin permissions, whoever it belongs to. Admin
stays on schoolz, behind two-step sign-in.

### Signing out

- **Sign out on Localz, Campz or Gradez** ends that site's sign-in only.
- **Sign out on schoolz** ends every site sign-in on every device, as it
  already does for schoolz itself (Supabase's default). Otherwise someone on a
  shared computer would leave Gradez open behind them.
- **Account → Security** lists every site and kind of device, with Sign out
  for each and for all of them.
- Changing the password ends all of them, and deleting the account deletes
  them.
- A sign-in ends after 90 days without use on Localz and Campz, and 30 days
  after it started on Gradez.

### Why not something else

- **One login cookie for all of `sitenaut.com`:** a flaw on any one site
  would expose the login for all of them, grades included.
- **Separate accounts, linked like billz:** several sign-ups and passwords
  for one person, and links that break when emails differ. The billz
  connection suits a product with its own users.
- **Supabase's own OAuth server:** in beta, and its access tokens have "full
  access to user data (same as regular session tokens)", with no custom
  scopes. The API would have to add the limits itself, and a site would still
  hold a token Supabase accepts. **Don't turn it on without first making
  `_verify_supabase_token` refuse tokens that carry a `client_id`.**

## Gradez is stricter

1. **Confirm it's you.** schoolz issues a Gradez code only if the person
   signed in within the last 5 minutes, read from the time in the Supabase
   token's `amr` claim. Otherwise it asks for Google or the password first.
2. **The API enforces it.** Once Gradez moves, schoolwork routes accept only
   a Gradez key, or a Backpack Capture key for sending pages. An ordinary
   schoolz sign-in is refused, so a stolen one can't read grades.
   **One named exception: the family feed** (`GET /family/feed`, `szf_` keys,
   `docs/FAMILY_FEED.md`). An app a family connected, such as billz, still
   gets assignments, instructions, materials and grades there. As today, a
   feed key can do nothing else except disconnect itself.
3. **No side doors.** These reach the same records and change in the same PR:
   - **My family** shows homework counts and a class under 50%
     (`routers/family.py`). Those move to Gradez. Managing children stays.
   - **The assistant** reads schoolwork for a signed-in parent
     (`services/chatbot_personal.py`). Those tools work only on Gradez; on
     schoolz it links there.
   - **Guardian invites, student logins, connecting Backpack Capture and
     connecting an app to the family feed** each hand someone or something
     access to a child, so each asks for the same confirmation.
4. **No analytics on the whole site**, which replaces today's rule that
   Gradez is only entered by a page load.

Family feed connections made before the move keep working, with no need to
connect again.

Limit: for someone who uses Google and is already signed in to it, confirming
can be a single tap. It stops a stolen schoolz sign-in, not a person holding
an unlocked phone. Two-step sign-in for parents is the later answer to that,
as an option.

To check while building: that renewing a session leaves the `amr` time alone.
If it doesn't, the API records the time of the confirmation itself.

## Addresses

New sites get short paths: `localz.sitenaut.com/food`,
`campz.sitenaut.com/r/<id>`. The router picks its routes by site, and one
helper builds every link, giving a full address when the link leaves the
site. Localz's Events tab becomes a link to Eventz.

Inside the API the old paths stay as the names pages are stored and counted
under (`/localz/food`), so visit history and stored crawler pages carry over.
nginx turns the address into that path for `/prerender`.

Each site also needs its own title, icon, web manifest, `robots.txt`, sitemap
and canonical address. A camp's page belongs to Campz only, so search engines
never see it twice. Emails link to the site they are about.

### How one app answers at several addresses

- **`frontend/src/lib/sites.ts`** is the only place a page's name becomes an
  address. Links, the visit counter and stored crawler pages all use the name
  (`/localz/food`); `createSiteHistory` sits between the router and the address
  bar, and turns a link to another site into a page load.
- **`backend/sites.py:page_url`** does the same for emails, the assistant's
  links, sitemaps and renders. Build a Localz link with it, never by hand.
- **`frontend/nginx.conf.template`** serves each site's page (`localz.html` is
  `index.html` with Localz's name and icons, made by `sitePages.ts`),
  robots.txt and sitemap, and sends old addresses on.
- **Monitoring** hides which listing is open at both addresses:
  `/localz/r/<id>` and `/r/<id>`.

### Moving Localz

1. Ship the code. Nothing changes: `localz.sitenaut.com` still redirects, from
   Cloudflare.
2. Point its DNS at `schoolz-web`, with a certificate. The web server now sends
   it to schoolz's `/localz`, so it still behaves the same.
3. Switch it on in one PR: `live` in `backend/sites.py`, and `VITE_LIVE_SITES`
   and `LOCALZ_ORIGIN` in `frontend/fly.toml`. A test fails unless all three
   agree. The privacy page and guide change in that PR.

Undoing step 3 puts everything back without touching DNS.

### Moving Campz

The camps page keeps its name inside the app, `/localz/camps`, and shows on
the narrowest site that has moved: Campz, else Localz, else schoolz.

- **A camp's own page** gets a second name, `/localz/camps/r/<id>`, because
  `/localz/r/<id>` doesn't say whether a listing is a camp. `listingPath`
  (`listing_path` in the API) picks the name, and a camp opened at the old one
  sends itself on: nginx can't tell, so it can't redirect.
- **Its look:** Localz's pages in violet (`data-site="campz"`), with a menu of
  its own and without the crisis lines and Quick exit.
- **It loads no analytics yet**: that waits for a measurement ID,
  `VITE_GA_CAMPZ_MEASUREMENT_ID`.

It is switched on in the same three places as Localz. Undoing that also has to
put `_CAMP_REMINDERS` back on Localz's routes (`backend/sites.py`), or nobody
could set a reminder there; a test checks.

**Still to do, once there is a measurement ID**, in one PR: set it in
`frontend/fly.toml`, say on the privacy page what Campz reports, and give
schoolz's own Google cookie `cookie_domain: "none"` (see "Analytics"). In
Google Analytics, turn **Enhanced measurement off** for Campz's property: its
outbound-click event would send the address of the camp someone chose.

### Old addresses

`/localz/*`, `/local` and `/gradez` redirect to the new sites, keeping the
query string. They start as temporary redirects (302) and become permanent
after two quiet weeks.

**Redirect loop to avoid:** `localz.sitenaut.com` answers with a permanent
redirect to `schoolz.sitenaut.com/localz/` today, and browsers remember
those. If schoolz then sent people back, a returning visitor would bounce
between the two forever. So:

1. Change that Cloudflare rule to a 302 now, before anything else.
2. Point schoolz's own redirects at addresses the old rule never covered:
   `/localz/` goes to `localz.sitenaut.com/?from=schoolz`, and so on.

## Analytics

Our own counter (`page_visits`) already separates the sites by path, so no
new data is stored. The visit report gets a section per site, and a visit
that came from one of our other sites says which.

Google Analytics runs on schoolz, Campz and Eventz, each with its own
measurement ID, so each has its own reports. It never loads on Localz or
Gradez.

- **Campz and Eventz are inside the Localz promise today**: the privacy page
  says nothing about a Localz visit reaches Google, and `isLocalzPath` covers
  `/localz/camps` and `/local`. Analytics starts on each only on its new
  address, with the privacy page changed in the same PR.
- **Google never learns which camp someone opened.** A camp's page is
  reported as `/r/:camp`, as our own counter does.
- **Each site's Google cookie is its own** (`cookie_domain: "none"`). By
  default gtag sets it for all of `sitenaut.com`, which would tie one
  person's visits together across sites and send the cookie to Localz and
  Gradez too. Campz's is set that way; schoolz's still has to change, in the
  PR that turns on Campz's analytics.
- **Turning analytics off covers every site.** The opt-out is a small cookie
  shared by `sitenaut.com` that holds only that choice
  (`lib/analytics.ts:writeOptOutCookie`). It shipped before Campz moved, so a
  choice saved per address had time to move into it.

The `team` flag is saved per address, so a staff sign-in sets it on each site,
and `?internal=1` works on all of them.

## What people will notice

- Signed-in people press Continue once per site.
- Things saved only in the browser start fresh on the new address: the
  Localz town, "What am I eligible for?" answers kept on the device, and the
  theme. Answers saved to an account carry over. We don't pass the
  device-only answers across, because they'd have to go through an address.
- New addresses start with little search ranking. The redirects pass on what
  the old pages had.

The privacy page changes in the same PR as each step.

## Order of work

Each step ships alone and can be undone alone.

| Step | What | Done when |
|---|---|---|
| 0 | Cloudflare: the Localz redirect becomes a 302 | the live address answers 302 |
| 1 (built) | Sign-in handoff, site keys, the list in Account → Security. Each site stays off in prod (`live` in `backend/sites.py`) until its own step | tests show each key is refused outside its own list |
| 2 (built) | Site switching, and Localz on its own address | old links land, old visitors don't loop |
| 3 (built) | Campz, after the duplicate camps are merged | reminders work from Campz |
| 4 | Eventz | `/local` lands there |
| 5 | Gradez, with the confirmation and every side door closed | a schoolz sign-in is refused on all schoolwork routes |

Tests that matter most: every signed-in route is refused to every site key
that doesn't list it (generated from `tests/snapshots/route_gates.txt`, so a
new route is covered by default), a code works once and only with its own
verifier, and signing out of schoolz ends every site sign-in.

Step 5's tests also check that a family feed key still gets schoolwork from
`GET /family/feed`, and that a Backpack Capture key can still use `GET /students`,
`POST /bucket3/import` and `POST /students/{id}/bucket3/capture-status`. The
iPhone version calls `GET /students` before every start, so losing it would
stop phone updates.

**Outside the repo:** DNS records and certificates for each address, the
Cloudflare rule in step 0, a Search Console entry per public site, and a
Google Analytics property each for Campz and Eventz.

## Decisions

1. **Google Analytics:** on for Campz and Eventz, off for Localz and Gradez.
2. **Homework counts and low grades on My family** move to Gradez.
3. **The assistant** answers grade questions only on Gradez.
4. **A Gradez sign-in** lasts 30 days.
5. **The family feed** keeps carrying schoolwork after Gradez moves, and
   connecting an app to it asks for the same confirmation as connecting
   Backpack Capture. Apps already connected stay connected.
