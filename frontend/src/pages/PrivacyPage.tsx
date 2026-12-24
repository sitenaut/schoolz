/** Plain privacy/cookies notice, linked from the persistent footer on every
 * page (AppShell). No consent popup by design: everything schoolz stores
 * about an anonymous visitor is functional or anonymous. Google Analytics
 * (lib/analytics.ts) is the exception: it sets a first-party cookie, so it
 * is disclosed below and has a per-device opt-out instead of a banner.
 *
 * Every row here is a promise: when what a feature stores, sends or logs
 * changes, this page changes in the same PR. The Localz rows follow
 * docs/LOCALZ_DESIGN.md; the upload row is the deliberate exception to "no
 * IPs" (frontend/CLAUDE.md). The codes that stand in for an address (survey,
 * audit, chat) can be turned back into it on purpose, and "Illegal content"
 * says so (CLAUDE.md, "IP codes are reversible on purpose"). */
import { SeoHead } from "../components/SeoHead";
import { useState } from "react";
import { isAnalyticsOptedOut, setAnalyticsOptOut } from "../lib/analytics";
import { usePrerenderReady } from "../lib/prerenderReady";

export function PrivacyPage() {
  usePrerenderReady(true);
  const [optedOut, setOptedOut] = useState(isAnalyticsOptedOut());
  return (
    <>
      <SeoHead
        title="Privacy & cookies · schoolz"
        description="What schoolz and Localz store about visitors and account holders, who else sees it, and how to delete it - no advertising or ad tracking."
        path="/privacy"
      />
      <h2>Privacy &amp; cookies</h2>
      <p className="note">Last updated December 24, 2026.</p>

      <p>
        schoolz ("we", "us") helps parents and guardians in South Jersey keep up with their kids' schools, and
        two more sites are part of it: Localz (localz.sitenaut.com) helps people find local help with food, housing,
        health and more, and Campz (campz.sitenaut.com) lists summer camps. This page covers all three. It explains
        what they store about you, who else sees it, and why. Questions or requests (including to access, correct, or delete your data) can be sent to{" "}
        <a href="mailto:enr@profitnaut.com">enr@profitnaut.com</a>.
      </p>

      <h3>You don't need an account to use most of this site</h3>
      <p>
        Schools, districts, the calendar, newsletters, lunch menus, the staff directory, local events, Localz and
        Campz are public, with no login. Registering is only needed for the optional personal layer: linking your own
        kids, narrowing the calendar to their schools, and Gradez, the page with their assignments and grades.
      </p>

      <h3>What we store, and why</h3>
      <h4>On your device</h4>
      <table className="table" style={{ marginTop: 8 }}>
        <thead>
          <tr>
            <th>What</th>
            <th>Where</th>
            <th>Why</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Your picked schools, and which are currently shown/hidden</td>
            <td>Your browser's local storage</td>
            <td>
              So the Today, Calendar, Lunch and Directory pages remember your schools without needing an account.
              The list itself stays on your device, but those pages ask our server for what they show: Today for
              each picked school, Lunch for the school on screen, Calendar for the whole list, and Directory for
              their districts. Our server doesn't save the list, but the addresses of those requests name the
              schools, and they reach our performance monitoring; Google Analytics is told the town, district and
              type of your first school and which schools' Today cards were shown (see "Measurement" below). If you
              fill in the survey, your picked schools are saved with it.
            </td>
          </tr>
          <tr>
            <td>The place and distance you choose on the Local events page</td>
            <td>Your browser's local storage</td>
            <td>
              So the page shows events near you. Your device's location is requested only if you press "Use my
              current location". The point is rounded to about half a mile and sent with the events request to
              work out distances; we don't save it in our database, but it's part of that request's address, which
              reaches our performance monitoring (below). An address or ZIP code you type is passed to the U.S. Census
              Bureau and OpenStreetMap geocoders to find it on the map, and isn't saved by us either.
            </td>
          </tr>
          <tr>
            <td>
              Your location in Localz or Campz: the county, and the ZIP code, area code or rounded point you set it from, and
              how far you want to look
            </td>
            <td>Your browser's local storage</td>
            <td>
              So Localz shows help that serves where you are, and Campz the closest camps. A ZIP code, area code or your device's location is
              turned into a county on your device, using a list of New Jersey ZIP codes built into the site - none
              of them is sent to us or anyone else. Your device's location is requested only if you press "Use my
              current location", and is rounded to about half a mile before it's kept. A search sends only the
              county name and, to list help closest first, a wide box around you (whole half-degrees of latitude
              and longitude, tens of miles across); your device measures the distances itself. What you type into Localz search is sent to us only to find matching listings - in the
              request body, never in the page address - and we don't save it. Localz and Campz pages never load
              Google Analytics, and nothing about a visit to either is reported to it. Which listing you open
              is stripped from our performance data.
            </td>
          </tr>
          <tr>
            <td>
              Your answers to "What am I eligible for?" in Localz (ages in your household, things like being a
              veteran, and which services you'd like to see first)
            </td>
            <td>Your browser's session storage, or its local storage if you tick "Remember on this device"</td>
            <td>
              So Localz can put the listings that fit you first. They're matched on your device against what each
              listing says about who it's for - your answers are never sent to us or anyone else, unless you choose
              to save them to your account (below). Without "Remember on this device" they're forgotten when you
              close the tab or press Quick exit. With it, they're kept under a name that doesn't say what they are,
              for 90 days at most, and "Forget this device" or Quick exit removes them at once. We never ask about
              gender, race or immigration status.
            </td>
          </tr>
          <tr>
            <td>Light/dark theme choice, and your language</td>
            <td>Your browser's local storage</td>
            <td>
              Remembers your display preferences between visits. If you're signed in, your language is also saved
              to your account, so it follows you to your other devices.
            </td>
          </tr>
          <tr>
            <td>Your choice to turn Google Analytics off, if you make it (below)</td>
            <td>A cookie holding only that choice, shared by our sites on sitenaut.com</td>
            <td>So turning it off once turns it off on every one of our sites, on this device.</td>
          </tr>
          <tr>
            <td>Your sign-in to Localz or Campz, if you use one</td>
            <td>A key in your browser's local storage on that site</td>
            <td>
              Keeps you signed in there with your schoolz account. Each site has its own, which works only for that
              site's features. Sign out of the site, or of schoolz, to end it.
            </td>
          </tr>
          <tr>
            <td>Login session</td>
            <td>A token set by our authentication provider, Supabase</td>
            <td>
              Strictly necessary to keep you signed in if you register. Set only if you create an account; not set
              for anonymous visitors.
            </td>
          </tr>
        </tbody>
      </table>

      <h4>Measurement</h4>
      <table className="table" style={{ marginTop: 8 }}>
        <thead>
          <tr>
            <th>What</th>
            <th>Where</th>
            <th>Why</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>
              Performance &amp; error data (page load times, which pages are used, JS errors, and the addresses of
              the requests a page makes to our server)
            </td>
            <td>Grafana Cloud, our monitoring provider</td>
            <td>
              We collect performance and error data to make the site faster. What your browser sends is tied to a
              random per-visit session, never to your name, email, or children, and isn't shared with advertisers.
              The request addresses in it name the schools you picked, what you search for on the Calendar, Local
              events and Directory pages, and the rounded point Local events searches from. Our server's own record
              of each request goes there too, with your account's number if you're signed in (never your name or
              email). Login tokens, invite links, which Localz listing or camp you opened, and other sensitive URL content
              are stripped before your browser sends anything. Gradez, the page with your child's schoolwork, sends
              nothing from your browser (our server still records its requests).
            </td>
          </tr>
          <tr>
            <td>A count of visits to each public page, and roughly where visitors came from (e.g. "facebook")</td>
            <td>Our database</td>
            <td>
              So we can tell whether a post about this project actually reached anyone.{" "}
              <strong>This is a running tally, not a record of you</strong> — we store one number per page, per
              day, per source, and nothing else. No id, no IP, no profile, no cookie, nothing that could be traced
              back to a person or linked between visits. Localz listings are counted together, never one by one:
              summer camps as one group and every other listing as another, so the tally can't say which listing
              anyone opened. If a link brings you here with a tracking code attached
              (Facebook adds one), we read it once to label the visit "facebook", and the tally keeps nothing else
              of it. It does stay in the page's address, so it appears in our web server's request log (see Fly.io
              under "Third parties"), but Google Analytics never receives it (below).
            </td>
          </tr>
          <tr>
            <td>
              Usage statistics from Google Analytics: which pages are viewed and which buttons are pressed (for
              example opening the assistant, adding a date to your calendar, signing in), device type (phone or
              computer), approximate area, how you got here, your language, whether you're signed in, how many
              schools you picked (up to 5), the town, school district and school type of the first of them, and
              which schools' pages and Today cards were shown
            </td>
            <td>A first-party analytics cookie, and Google Analytics</td>
            <td>
              So we can see which towns and districts actually use schoolz and which pages help, and so this project
              can be shown to the districts it serves. Advertising features and Google signals are turned off, and
              we send Google no name, email or account number. If you're signed in with children linked, your
              schools start with your children's schools, so Google learns the town, district and type of your
              child's school and sees their school's Today card, but not who you or they are. A personal page's
              views are reported only by its section ("account", "family"), never with anything on them. Every
              event, a button pressed included, carries the same cleaned-up address as the page views: the page's
              path and any utm_ campaign tags, never anything else after the "?" in the address, an invite link or
              a Localz listing. Localz, Campz and Gradez report nothing to Google Analytics. You can{" "}
              <button
                type="button"
                className="linklike"
                onClick={() => {
                  setAnalyticsOptOut(!optedOut);
                  setOptedOut(!optedOut);
                }}
              >
                {optedOut ? "turn analytics back on for this device" : "turn analytics off for this device"}
              </button>
              {optedOut ? " (currently off)" : ""}; that stops Google Analytics only, not the performance data or the
              visit count.
            </td>
          </tr>
        </tbody>
      </table>

      <h4>If you have an account</h4>
      <table className="table" style={{ marginTop: 8 }}>
        <thead>
          <tr>
            <th>What</th>
            <th>Where</th>
            <th>Why</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>
              Account info (email, username, language), your linked children (name, student ID, school), guardian
              invites
            </td>
            <td>Our database</td>
            <td>
              Powers the personal layer described above. A child's record is shared only with the guardians linked
              to it — by an invite, or when two guardians add the same child, in which case every linked guardian
              is told — and is never made public.
            </td>
          </tr>
          <tr>
            <td>
              Your sign-ins to our other sites, such as Localz and Campz: which site, the kind of device (like "iPhone"), when you
              signed in and when it was last used
            </td>
            <td>Our database</td>
            <td>
              So you can use one account on all of them and sign any of them out from the Account page. Each sign-in works
              only for that site's own features and can't see your children or their schoolwork. It's deleted when you sign
              it out, sign out of schoolz, change your password or delete your account, and stops working after 90 days
              without use.
            </td>
          </tr>
          <tr>
            <td>
              Your child's schoolwork in Gradez: the school-portal pages you send from Backpack Capture, what's read
              from them (assignments, due dates, grades, class schedule, announcements, teachers' email addresses),
              and each update's log
            </td>
            <td>Our database</td>
            <td>
              Only if you send pages from the{" "}
              <a href="/backpack-capture/privacy">Backpack Capture</a> browser extension. The pages are read by our
              own code, not by an AI service, into your child's due/missing/done lists and grades, which every
              guardian linked to that child — and the child, if they have their own login — can see. We keep each
              page as the extension sent it, with all the text it showed (on Classroom that includes the signed-in
              Google account's name and email), until you delete your account, so it can be read again when we
              improve the reader; no page in schoolz shows that copy. For each kind of page, the people who look
              after Gradez see one example address, which for Genesis can include a student ID. Each update also
              sends a log of how it went, which only the people who help with Backpack Capture problems can read
              (the Backpack Capture page says what's in it and how long it's kept). While a computer is connecting
              the extension, the connect request keeps a code made from your IP address, so no one connection can
              flood them; it's deleted once the request has been expired for a day, the next time anyone starts
              connecting a computer.
            </td>
          </tr>
          <tr>
            <td>
              Things you add about your child's classes: specials days, late-work policies, teacher exceptions, and
              help requests your child sends from Gradez
            </td>
            <td>Our database</td>
            <td>
              Facts about the child are shared with every guardian linked to them. A help request records which
              assignment and what kind of help; the message itself is sent from your child's own email app — we
              never send email to teachers.
            </td>
          </tr>
          <tr>
            <td>Your own preferences: renamed or recolored classes, "I've paid this" ticks, notification read-state</td>
            <td>Our database</td>
            <td>Kept per account, so another guardian of the same child never sees them.</td>
          </tr>
          <tr>
            <td>
              Your saved Localz answers ("My services profile"): the same answers as "What am I eligible for?",
              and the date you agreed to save them
            </td>
            <td>Our database, encrypted with a key of its own</td>
            <td>
              Only if you turn on "Save to my account" and agree on a separate screen that explains it first, so
              you can use the same answers wherever you're signed in. Only you can see them: not other guardians,
              even ones linked to the same children, not schools, and no page, report or tool in schoolz shows them
              to the people who run the site. They're stored as one locked block that our server opens only to
              show it to you, and they're never used for anything else or sent to an AI service. Delete them with
              one tap in Account, My services profile, or by withdrawing your consent; they're deleted right away,
              and with your account if you delete it. Like everything else, a deleted copy can remain in our
              encrypted backups until they're replaced (see "How long we keep it").
            </td>
          </tr>
          <tr>
            <td>Summer camp reminders: which camps you asked us to remind you about, and when</td>
            <td>Our database</td>
            <td>
              Only if you press "Remind me when registration opens" on a camp while signed in. We use it only to
              email you, at your account's address, when that camp's registration opens or it posts next summer's
              details. Only you can see your reminders; our team sees only how many reminders each camp has, never
              whose they are. Remove one on the camp's page or on the Summer camps page; they're deleted with your
              account.
            </td>
          </tr>
          <tr>
            <td>A child's own login (email, and which child it belongs to)</td>
            <td>Our database, and Supabase for the sign-in</td>
            <td>
              Only if a guardian invites the child to sign in to Gradez. The child sees the same schoolwork their
              guardians do. Gradez loads no analytics.
            </td>
          </tr>
          <tr>
            <td>Gmail read-only access token (site administrators only)</td>
            <td>Our database, encrypted at rest</td>
            <td>
              Used solely to find school newsletter links in an inbox an administrator connects to keep the public
              pages current. We never send, delete, or modify email. Guardians aren't offered this.
            </td>
          </tr>
          <tr>
            <td>If you list a program on Localz: your account email, the contact person you give us, and the emails we send you</td>
            <td>Our database; the emails go out through Google (Gmail)</td>
            <td>
              Seen by our reviewers, to check the listing is really yours. We email you about your request, codes to confirm it's
              you (to the email address published for the program), and a reminder every few months to check your listing. Our copy of each email is erased once it's sent; Gmail keeps
              one in our sent mail. People looking for help are never emailed.
            </td>
          </tr>
        </tbody>
      </table>

      <h4>Things you choose to send us</h4>
      <table className="table" style={{ marginTop: 8 }}>
        <thead>
          <tr>
            <th>What</th>
            <th>Where</th>
            <th>Why</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Your messages to the assistant (the chat button), and its answers</td>
            <td>Sent to our AI provider (Anthropic, unless we switch it; see below); not saved by us</td>
            <td>
              To answer your question. The conversation is kept in your browser tab, so it survives a reload, and
              is gone when you close the tab, clear the chat, or sign in or out; each message sends the
              conversation so far to the AI provider. If you're signed in, the assistant can look up your own
              children's schedules and schoolwork to answer you, read-only, and what it looks up goes to the AI
              provider along with the conversation. Our server logs record which lookups the assistant made — for
              public lookups, what it searched for; for community resources, only the category and county, never
              the words; for your children, only which kind of lookup — never your messages. To keep the
              assistant from being flooded, we count messages per internet connection over 10 minutes using a
              code made from your IP address rather than the address itself; counts more than a day old are
              deleted the next time anyone starts chatting. The people who run schoolz can switch the assistant to
              Google (Gemini), DeepSeek or Alibaba Cloud (Qwen) instead, separately for signed-in and anonymous
              visitors; whichever is chosen receives the same things.{" "}
              <a href="https://www.anthropic.com/legal/privacy" target="_blank" rel="noopener noreferrer">
                Anthropic's privacy policy
              </a>{" "}
              covers what it does with the text it receives, and each other provider's own policy covers theirs.
            </td>
          </tr>
          <tr>
            <td>Your name, email and message, if you use the contact form, and which account sent it if you're signed in</td>
            <td>Our database</td>
            <td>
              Read by the people who run schoolz so we can answer you. Name and email are optional. If you're signed
              in, the message is linked to your account.
            </td>
          </tr>
          <tr>
            <td>
              If you ask to be listed on Localz without an account: your organization's name, phone number, town and
              what it provides, your name, your email if you give it, and a code made from your IP address
            </td>
            <td>Our database; a confirmation email goes out through Google (Gmail)</td>
            <td>
              So a reviewer can call you back to set up the listing; only our reviewers see it. If you gave an
              email address, we email you to say we have your request. The code made from your IP address limits
              how many requests one internet connection can send in an hour and a day; like the others, the people
              who run schoolz can turn it back into the address (see "Illegal content" below). The form runs the
              same Cloudflare person check as the upload form.
            </td>
          </tr>
          <tr>
            <td>
              Your survey answers (the schools you picked, what you said is hard to find, your comments, and your
              name and email if you chose to give them)
            </td>
            <td>Our database</td>
            <td>
              Only if you fill in the <a href="/survey">survey</a>. Name and email are optional and blank by
              default; your email is never shared with the district or anyone else — it's only so we can follow up.
              Your comments may be quoted to the district <strong>without your name</strong> unless you explicitly
              tick "you can use my name."
            </td>
          </tr>
          <tr>
            <td>
              Proof a survey response is genuine: the date and time it arrived, which browser sent it, and a
              code made from your IP address that stands in for your internet connection
            </td>
            <td>Our database</td>
            <td>
              So a stack of responses can be shown to the district as real, separate people rather than one person
              submitting over and over. We don't keep your IP address itself, only the code, but the people
              who run schoolz can turn the code back into the address (see "Illegal content" below). It isn't used
              to track you, isn't tied to your browsing, and isn't shared with anyone: the copy we give the district
              numbers the senders instead.
            </td>
          </tr>
          <tr>
            <td>
              A security record of sign-ins and account and access changes: when you sign in, change or reset your
              password, delete your account, accept an invitation to a child's records, remove a student's login, or connect or
              disconnect a Backpack Capture computer, or sign in to or out of our other sites, plus everything admins do to accounts, roles, keys, connected inboxes,
              the assistant's settings and Localz listings
            </td>
            <td>Our database</td>
            <td>
              So we can always answer "who changed this, and when". Each entry holds what was done, by which
              account, the date and time, and a code made from your IP address in place of the address itself. Never passwords,
              invitation links or the contents of anything. Entries can't be edited or deleted, are seen only by
              the people who run schoolz, and stay after the account they mention is deleted.
            </td>
          </tr>
          <tr>
            <td>
              Where an upload came from: your IP address, which browser sent it, the page it was sent from, the date
              and time, and a fingerprint (hash) of the file
            </td>
            <td>Our database</td>
            <td>
              Only if you use the <a href="/upload">upload form</a>, or ask the assistant to send us a link for you,
              and unlike the survey this is your <strong>real IP address</strong>. It's the one place a stranger can
              put a file or link on this site, so we keep a record of who sent what to protect the families who use
              it. The record is kept even if the
              upload is deleted or refused, is seen only by the people who run schoolz, and is handed to law
              enforcement or the National Center for Missing &amp; Exploited Children if someone uploads illegal
              content. It isn't used for advertising or to track you around the site. That form also runs
              Cloudflare Turnstile, a check that you're a person, which is loaded from Cloudflare only on that page and
              on Localz's forms for providers.
            </td>
          </tr>
        </tbody>
      </table>

      <h3>Illegal content</h3>
      <p>
        <strong>Don't upload, post or send anything illegal anywhere on schoolz or Localz</strong> - through the
        upload form, a Localz listing, the survey or contact form, the assistant, or anything else. That includes
        child sexual abuse material, which we are required by law to report. If you do, we will remove it, report it
        to law enforcement (and, for material that exploits children, to the National Center for Missing &amp;
        Exploited Children), and <strong>give them your IP address</strong> and anything else we hold about where it
        came from.
      </p>
      <p>
        Apart from our web server's request log (see Fly.io under "Third parties"), we keep your real IP address
        only when you send something through the upload form (above), or ask the assistant to send us a link for
        you (and, for the people who run schoolz, when one of them connects a script to the site); just visiting
        that page, or chatting, doesn't add you to the upload records. Everywhere else this page says we keep a code made from your IP address
        instead, and that code isn't one-way: the people who run schoolz can turn it back into the address. We do
        that only to deal with illegal content or abuse of the site, or when the law requires it.
      </p>

      <h3>Where AI is used</h3>
      <p>
        We use Anthropic's Claude for the assistant (above; the people who run schoolz can switch it to Google's
        Gemini, DeepSeek or Alibaba Cloud's Qwen), to read public school newsletters, calendars and flyers
        (including a file sent through the upload form, with its note, when a reviewer has it read), to translate
        public school content into Spanish, Chinese, Korean and Hindi, to read who a Localz listing serves, and for
        two Gradez helpers. Those two send the least they can: a "how to approach this" tip gets only an
        assignment's title and class name, shared by everyone in that class; and reading a late-work policy gets
        only the syllabus paragraph you paste. Your Localz answers (on your device or saved to your account) and
        location never go to an AI service.
      </p>

      <h3>What we don't do</h3>
      <ul>
        <li>No advertising or ad-tracking cookies of any kind — Google Analytics runs with advertising features off.</li>
        <li>No selling or sharing your data with advertisers or data brokers.</li>
        <li>No cross-site tracking — nothing here follows you to other websites.</li>
        <li>
          No names or emails in our performance/error monitoring — what your browser sends is tied to a random
          per-visit session, and our server's own logs note only a signed-in request's account number.
        </li>
        <li>
          No newsletters or alerts by email. Most people only ever get sign-in mail from Supabase; the only other
          email schoolz sends is about Localz listings, to people who ask to list or manage one (above).
        </li>
      </ul>

      <h3>Why there's no "accept cookies" popup</h3>
      <p>
        schoolz serves families in New Jersey, and the only non-essential thing it uses is the usage analytics
        described above, with advertising turned off. Rather than a popup, there's an opt-out you can use
        on this page at any time, and this notice says exactly what is collected. If that ever changes (for example
        ads, or analytics that identifies you), this notice and a real consent choice will change with it.
      </p>

      <h3>Third parties involved</h3>
      <ul>
        <li>
          <strong>Supabase</strong> — handles sign-in, and hosts our database.
        </li>
        <li>
          <strong>Fly.io</strong> — hosts the website and backend. Like most web servers, ours writes a line to
          Fly.io's logs for each page your browser loads from it, with the page's address, the page you came from,
          your browser and your IP address; Fly.io keeps those logs for a limited time. To keep one connection
          from overloading the site, our backend also counts recent requests per IP address. That count is only
          in memory, is gone within minutes, and is never saved.
        </li>
        <li>
          <strong>Anthropic</strong> — the AI service described above.
        </li>
        <li>
          <strong>Google (Gemini), DeepSeek and Alibaba Cloud (Qwen)</strong> — only if we switch the assistant to
          one of them (above).
        </li>
        <li>
          <strong>Google Analytics</strong> — receives the usage statistics described above.
        </li>
        <li>
          <strong>Google (Gmail)</strong> — sends our email: sign-in mail for Supabase, and the Localz emails
          described above.
        </li>
        <li>
          <strong>Grafana Cloud</strong> — receives the performance/error data described above, plus our server's
          metrics and logs (each request's address and, if you're signed in, your account's number). No names,
          emails, schoolwork or chat messages pass through it.
        </li>
        <li>
          <strong>Cloudflare</strong> — stores our encrypted nightly backups, and runs the person check on the
          upload form and Localz's forms for providers.
        </li>
        <li>
          <strong>GitHub</strong> — runs the nightly backup job, which encrypts the backup before storing it.
        </li>
        <li>
          <strong>U.S. Census Bureau and OpenStreetMap</strong> — only an address or ZIP code you type on the Local
          events page, to find it on the map.
        </li>
      </ul>

      <h3>How long we keep it</h3>
      <ul>
        <li>Account data is kept until you delete your account.</li>
        <li>
          Saved Localz answers are kept until you delete them, withdraw your consent, or delete your account,
          whichever comes first. Answers remembered on your device expire after 90 days.
        </li>
        <li>
          Our database is backed up every night, and each backup is encrypted before it's stored. Daily backups are kept 35
          days and the first-of-the-month backup 400 days, so something you delete can survive in an encrypted
          backup for up to about 13 months before it's gone for good. Backups are only ever used to recover from a
          failure.
        </li>
        <li>
          Contact messages, survey responses, upload records and requests to be listed on Localz are kept until we
          delete them.
        </li>
        <li>
          Backpack Capture update logs are deleted once they're 30 days old, or 90 days after you report a problem
          with one; old logs are cleared out whenever a new one arrives, so not on the exact day.
        </li>
        <li>Security records of account and access changes are kept permanently.</li>
      </ul>

      <h3>Your rights</h3>
      <p>
        You can clear your browser's storage at any time to remove everything kept on your device. If you have an
        account, you can remove a child from your account on the My family page, and delete your whole account on
        the Account page. Deleting your account removes your login, your links to your children, your invites,
        your notifications, your own preferences, your saved Localz answers and your consent records, and the
        Backpack Capture pages you sent, their update logs and the computers you connected. A contact message you
        sent stays, no longer linked to you. A child's record
        and schoolwork stay for any other guardian still linked to them; if you were the last one, email us and we
        will delete the child's record too. Email us as well to correct inaccurate data or to ask what we hold
        about you.
      </p>
    </>
  );
}
