# Admin and team guide

This guide is for people who help run schoolz. It covers the admin pages at https://schoolz.sitenaut.com/admin: how you get in, how to sign in safely, what each tab does, and the rules that protect families.

What you see depends on the access you've been given. If a tab or button in this guide isn't there for you, you don't have the permission for it. Ask a super admin.

For the parts of schoolz every family uses, see [README.md](README.md). For accounts, see [accounts-and-family.md](accounts-and-family.md).

## Get admin access

### Make an account first

1. Make an ordinary schoolz account and sign in once. See [accounts-and-family.md](accounts-and-family.md).
2. Tell a super admin the email you signed in with.

You only show up on the super admin's list after your first sign-in. Making an account never gives you admin access on its own.

### Super admin or a role

There are two kinds of admin access:

- **A role.** A role is a named set of permissions, such as "Newsletter editor". A super admin creates roles and gives them to people. You can hold more than one role. A role covers every school and district; it can't be limited to one district.
- **Super admin.** A super admin holds every permission. Only super admins can open **Users & roles**, **API keys**, **Connected apps**, **Secret access** and **Audit log**, and only they can make or remove other admins. No role can be given that power.

### When your access starts

A new role, or a change to one, applies on your very next action. The tabs you see are loaded when the page loads, so reload the page to see new ones.

Once you have any admin access, a wrench icon named **Admin** appears at the top of every page. Press it to open the admin pages. They open on the first tab you're allowed to see.

## Two-step sign-in

Admin pages on schoolz need two-step sign-in: your password (or Google) plus a 6-digit code from an authenticator app on your phone. This means a stolen password alone can't open them. Families who don't have admin access are never asked for a code.

### Set up your authenticator app

Do this once, as soon as you're given admin access.

1. Install an authenticator app on your phone, such as 1Password, Google Authenticator or Authy.
2. On schoolz, press your name at the top right, then **Account**.
3. Press **Security**. Find the **Two-step sign-in** card. It says **Off**.
4. Press **Set up an authenticator app**.
5. Scan the QR code with your authenticator app. If you can't scan it, type in the key shown under **Can't scan? Enter this key instead**.
6. Type the code the app shows into **6-digit code**, then press **Turn on**.

The card now says **On**. You'll see "Two-step sign-in is on".

If you try to open an admin page before you've done this, you'll see **Set up two-step sign-in**. Press **Set it up** and follow the steps above.

### Enter your code

The first time you open an admin page after signing in, schoolz shows **Enter your code**. Open your authenticator app, type the current code into **6-digit code**, and press **Continue**.

If you see **Couldn't check your two-step sign-in**, check your connection and press **Try again**.

Some admin tools sit on public pages, not under the **Admin** icon (for example, editing a school's hours). They need the code too. If saving there fails because two-step sign-in is required, open the **Admin** icon first, enter your code, then go back.

### Lost your phone?

There's no button in schoolz that resets someone else's authenticator. Contact the owner.

API keys don't use two-step sign-in. Instead, a super admin approves each one in a signed-in browser (see "API keys" below).

## The admin tabs at a glance

The tabs appear in this order. "Who sees it" uses the permission names exactly as they appear when a super admin edits a role, under **Can view** or **Can change**. Change access always includes view access for the same area.

| Tab | What it's for | Who sees it |
| --- | --- | --- |
| **Overview** | Scan health, visit counts, survey download, shortcuts | **Analytics & survey** (view) |
| **Inbox** | Messages from the public contact form and family problem reports | **Contact inbox** (view) |
| **Support** | Backpack Capture update logs | **Backpack Capture support** (view) |
| **Submissions** | Flyers and links the public uploads | **Community submissions** (view) |
| **Localz** | Review Localz listings from providers | **Localz provider listings** (view) |
| **Checks** | Answer the questions that need a person to look something up, such as which menu on a vendor's site is a school's | **Data checks** (view) |
| **Newsletters** | Newsletter pages schoolz reads | **Newsletters** (change) |
| **Scans** | Every scheduled scan and its results | **Scheduled scans** (view) |
| **Audit** | The data audit: how current each school's information is | **Data audit** (view) |
| **Email scanner** | Gmail inboxes scanned for newsletter links | **Gmail & email scanners** (view) |
| **Chatbot** | Which AI provider and model the assistant uses | **Chatbot settings** (view) |
| **Import/export** | Copy the whole school setup in or out | **Export config** (view) |
| **Users & roles** | Who has which access | Super admins only |
| **API keys** | Keys for scripts and agents | Super admins only |
| **Connected apps** | Apps that read your own family's data | Super admins only |
| **Secret access** | Requests to use the live site's secrets | Super admins only |
| **Audit log** | Sign-ins and access changes | Super admins only |

There's no tab for schools and districts. Those tools sit on the public school pages (see "Schools and districts").

When a page lets you look but not change, the change buttons are simply missing.

## Overview

Page: https://schoolz.sitenaut.com/admin/overview

### Check that scans are healthy

If you also have **Scheduled scans** (view), the **Scan health** card shows enabled scans by their last result: **Enabled**, **Healthy**, **Warnings** and **Failing**. **Scheduler seen** is when the scheduler last checked in. It checks in every 30 seconds; if this is out of date, no scan is running. Tell the owner.

Press **Open jobs** or any tile to go to **Scans**.

### See visits

The **Campaign** card shows visit counts, where visitors came from, and a funnel (read the write-up, opened the survey, completed it, picked their schools). Visits are counted by the server, so ad blockers don't hide them. Open **Day-by-day / page / source detail** for the breakdown. These are visits, not people.

### Download survey responses

Under **Manage**, press **Survey responses** to download every answer to https://schoolz.sitenaut.com/survey as a spreadsheet.

The other cards under **Manage** are shortcuts. A shortcut only works if you also have that tab's permission.

## Schools and districts

You need **Schools & districts** (change) for anything in this section.

### Add or fix a school's hours and bell schedule

1. Open the school's page, for example from https://schoolz.sitenaut.com/schools.
2. Under the school's name, press **Edit** next to the regular hours. If there are none yet, press **Add hours & bell schedule**.
3. Fill in **Start time**, **End time**, **Early dismissal time** and **Delayed opening time**.
4. Optionally add periods under **Period-by-period schedule** with **+ Add period**. This powers the "what period is it now" chip.
5. Press **Save changes**.

### Adding a school

https://schoolz.sitenaut.com/schools has an **Add a school** box (**School name**, then **Add school**). Be careful with it:

- It creates the school from its name alone, with no district and no school type.
- The school's web address is made from the name when it's created and never changes after that. A typo stays in the address for good.
- There's no button to delete a school.

New districts and schools are normally added from a prepared setup file through **Import/export** (see below). Check with the owner before adding one by hand.

### Other changes

A school's website address, short name, district details and high-school class pages have no editing screen. Ask a super admin. On the live site these changes go through an API key, never through the database directly.

## Scans

Page: https://schoolz.sitenaut.com/admin/scans (the page is called **Scheduled jobs**)

Scans keep the site current: district calendar feeds, school websites, newsletters, lunch menus, staff lists, email scanners and more. Each one runs on a schedule. Adding a school or district creates its scans automatically.

With **Scheduled scans** (view) you can see every scan and its history. To run, pause, edit or delete one, you need **Scheduled scans** (change).

### Find a scan

Type in the search box (**Search jobs, schools, URLs, error codes, job id…**). Narrow the list with the tiles (**All jobs**, **Healthy**, **Warnings**, **Failing**, **Never run**), the kind filter, or **Enabled only** / **Paused only**.

### Re-run a school's calendar

1. Search for the school's name. A calendar that comes from the district is listed under the district's name, so try that too.
2. Find the calendar scan in the list and press **Run now** (the play button) on its row.
3. Wait. A toast tells you how it went. If it takes a while, you'll see "Still running"; check back on the scan's **Runs** tab.

You can also run every scan for one school from the data audit (see "Data audit").

A scan that's already running can't be started again until it finishes.

### Read a scan's results

Press a row, or **Details & run history**, to open it. The **Runs** tab lists each run, newest first. Press **Why?** on a warning or failure to see the reason. The top of the window shows what the scan reads (its web address) and a **Job id** with a **Copy** button, which is the first thing anyone will ask for.

What each result means:

- **Success**: it ran and found what it expected.
- **Warning**: it ran, but something's off, most often that it found nothing. Treat a warning that found nothing as a problem, not "nothing new": it usually means the school's site changed.
- **Failed**: it didn't finish. The run shows an error code and the stage it stopped at. The code **abandoned** means the run was cut off partway (for example by a restart) and cleaned up later.
- **Running**: it's running now.
- **Queued**: you pressed **Run now** and it's waiting to start. On the live site scans run on a separate machine, which starts it as soon as it has room.
- **Skipped**: it didn't run. Either another run of the same scan was already going, or it's one of the scans that rests after finding nothing several times in a row (its scheduled runs are skipped for a while; **Run now** always runs).
- **Never run**: it hasn't run yet.

Each run also says whether it was **manual** or **scheduled**.

### Pause a scan

Switch it off in the **On** column, or open **Edit** and switch off **Enabled**. A paused scan stays listed and never runs on its schedule, but you can still press **Run now**.

### Delete a scan

**Delete** removes the scan and its history. The confirmation says the school, district or newsletter isn't affected. That isn't true for local events scans: deleting one deletes the events it brought in, from every source no other scan still lists. Removing a source from a local events scan's settings does the same to that source's events. To stop a local events scan, pause it instead.

## Newsletters

Page: https://schoolz.sitenaut.com/admin/newsletters. You need **Newsletters** (change).

Each row is a newsletter page (Smore or similar) that schoolz reads. What it finds goes on that school's page and calendar, or the whole district's if the newsletter belongs to the district.

### Track a newsletter

1. Press **Track a newsletter**.
2. Paste the newsletter's own page into **Smore URL** (not an author's profile page, which lists many issues).
3. Optionally give it a **Label**.
4. Under **Belongs to**, pick **A school** or **A whole district**, then pick the **School** or **District**.
5. Choose how often to read it under **Schedule**. Leave **Enabled** on to scan on schedule.
6. If the newsletter publishes a brand-new address every issue, switch on **Run once** instead. It scans once, right away, then stops.
7. Press **Add newsletter**.

### Check what a newsletter produced

Press the row, or **Content & details**. The **Content** tab shows what was read from it. The **Overview** tab shows the schedule, **Last scanned**, any **Last error** and the **Latest summary**.

### Run a newsletter now

Press **Run now** on its row. It's greyed out when the newsletter isn't scheduled; press **Edit** and turn it on first.

### Re-extract a newsletter

**Force re-extract every block** reads everything the newsletter has ever had again, not just new parts. Only do it when items are missing. A newsletter that was already read correctly gets duplicate items.

### Give a found newsletter a school

An email scanner without a school adds the newsletters it finds with no school. Find the newsletter here, press **Edit**, and set **Belongs to**.

### Remove a newsletter

**Remove** stops scanning it and deletes its schedule. What it already put on the calendar stays.

## Email scanner

Page: https://schoolz.sitenaut.com/admin/email

An email scanner reads a Gmail inbox that receives school emails and picks out newsletter links. To connect an inbox or add, run, edit or remove a scanner, you need **Gmail & email scanners** (change).

You only see your own connected inboxes, your own scanners and the links they found. Another admin's scanners don't show up for you. If you only have view access and haven't connected anything, the page is empty.

### What's kept, and what isn't

A scanner keeps **only** links to public newsletter pages of the kinds you tick. It never keeps an email's text, subject or sender. Web addresses are trimmed to the newsletter's public address, so a "view in browser" link doesn't carry the reader's subscriber code. Click-tracking and short links are skipped and never opened. Images and attachments are never kept.

### Connect a Gmail inbox

1. Press **Connect Gmail** in the **Connected Gmail accounts** card.
2. Sign in to Google in the window that opens and allow access. schoolz gets read-only access to that inbox.

### Add a scanner

1. Press **Add a scanner**.
2. Give it a **Name** and pick the **Inbox**.
3. Fill in **From contains** and **Subject contains** (comma-separated). Keep these narrow so the scanner only reads school mail. If both are empty, it reads every email in that inbox.
4. Under **Keep links to**, tick the kinds of newsletter links to keep.
5. Pick the **School** if the scanner is for one school. Its newsletters become that school's, and their scans are scheduled right away. Without a school, a found link waits on **Newsletters** for someone to assign it.
6. Set the **Cron expression** (the schedule), then press **Add scanner**.

### Run a scanner now

Press **Run now** on its row. The second button, **Run now, re-reading emails that had no newsletter links**, also goes back over emails where nothing was found before.

### Disconnect an inbox

Press **Disconnect**. Its scanners stay but can't read mail until it's connected again. Links already found stay.

## Uploads and submissions

### How uploads arrive

Anyone can send a flyer, newsletter or link at https://schoolz.sitenaut.com/upload (photos and PDFs up to 15MB). Nothing sent this way goes on the site by itself. Each one lands in **Submissions** as pending for a person to review.

### Review a submission

Page: https://schoolz.sitenaut.com/admin/submissions (**Submissions inbox**). You need **Community submissions** (view) to look, and (change) to act.

1. Press a row to open it.
2. Check **What was sent** and the **Sender's note**.
3. Under **Filing**, pick the **School**. Local events don't need one. Use **Admin notes** for notes to other admins.
4. For a file, press **Read this upload**. schoolz reads it into draft calendar items. Nothing is public yet.
5. Check each item against the page. Fix one with **Edit** (the pencil), or add a missing one with **Add**.
6. For each item, choose where it goes: **This school's calendar**, **The whole district's calendar** or **Local events**.
7. Tick the items to publish. Read every warning under an item; some warnings mean the item isn't ticked for you. If an item says it's already on the calendar that day, press **Replace that one with this** to replace the old item, or leave both.
8. Press **Publish** (the button shows how many items). If it says **Pick a school to publish**, set the school under **Filing** first.

Publishing marks the submission approved. Items mentioned without a date sit under **Mentioned with no date**; give one a date with **Edit** if you want to publish it.

### Take an item back down

Open the submission and press **Unpublish** on the item. If it replaced an older item, the older one comes back. The draft stays, so you can fix it and publish again.

### Turn a submission down

Press **Reject**. To remove it completely, press **Delete submission** (or **Delete** on its row in the list). Deleting doesn't take down items already published from it, so unpublish them first.

### Add one yourself

Press **Add one** on the submissions list, choose **A file** or **A link**, and press **Add and open**.

### The upload log

**Upload log**, under the list, records every attempt to send something, including refused ones and ones whose submission was deleted. It shows each sender's real IP address. That record is kept on purpose, so families stay protected. It stays inside schoolz.

If something sent in looks illegal, don't pass it around. Tell the owner straight away.

## Inbox

Page: https://schoolz.sitenaut.com/admin/inbox. You need **Contact inbox** (view).

The Inbox holds messages from the public contact form at https://schoolz.sitenaut.com/contact. Every admin who can see it shares the same inbox. When there's something new, an inbox icon with a count appears at the top of the page.

- **Reply** opens your own email app, addressed to the sender.
- With **Contact inbox** (change), opening the Inbox marks every message read for everyone. **Mark unread** puts one back. **Delete** removes a message for every admin, for good.

### Family problem reports

Parents who use Backpack Capture can press **Report a problem** on My family. Their report arrives in the Inbox. It names the update it's about by a reference, and on purpose names no child. If you have **Backpack Capture support**, press **Open update log** to see the full log on the **Support** tab.

## Support

Page: https://schoolz.sitenaut.com/admin/support. You need **Backpack Capture support** (view).

This tab shows the log each Backpack Capture update sends: which accounts and class pages it opened, where it stopped, and what it sent. It never holds what was on the pages. A log does name the children and their class pages, so treat it as private. See [backpack-capture.md](backpack-capture.md) for how the extension works.

### Find a family's update log

- Switch on **Reported problems only** to see only updates a parent reported.
- Or type the reference from the parent's report into the search box (for example `3F9A12BC`).
- Press a row to open the log. **Update** shows **needs a look** or **fine**, and **reported** if the parent reported it. Press **All logs** to go back.

Logs are deleted after 30 days, or 90 days once reported.

## Localz review

Page: https://schoolz.sitenaut.com/admin/resources/onboarding (**Localz listings**). The **Localz** tab shows a count when something is waiting.

You need **Localz provider listings** (view) to look and (change) to decide. Contact details and confidential addresses on these pages are for checking only and are never published. For the provider's side, see [localz-providers.md](localz-providers.md).

The page has three tabs: **New listings**, **Held edits** and **Live listings**.

### Approve a new listing

1. On **New listings**, press a request. Filter with **Waiting**, **Changes requested**, **Approved**, **Rejected**, **Withdrawn** or **All**.
2. Read **Automatic checks**. They're prompts to look closer, not verdicts.
3. Check **Who sent it** and **The listing**. To fix something yourself, press **Edit before approving**, then **Save edit**.
4. Look at **Likely duplicates**. If it's already listed, see "Merge a duplicate" below.
5. Work through the **Reviewer checklist** and tick each item:
   - **The organization exists**
   - **I called the listed number and the submitter is connected to it** (this verifies their account, so their quick updates publish without review)
   - **Required core is complete and plausible**
   - **Not a duplicate**
   - **Confidential address handled**
6. Add a **Note** if you like (the provider sees it), then press **Approve**.

**Save checklist** keeps your ticks without deciding. When NJ 211 lists an email for the listing, the call isn't needed: the provider confirms by a code sent there instead, and their changes wait for review until then.

No email or text goes out with your decision. The provider sees it in their portal, so call them if it matters.

### Send a listing back, or reject it

- **Request changes**: write what needs changing under **What needs changing**, optionally pick the fields to highlight, and press **Send back**.
- **Reject**: pick a **Reason** (for example **Couldn't verify it** or **Looks unsafe or a scam**), add a polite **Note** if you want, and press **Reject**.

### Merge a duplicate

Under **Likely duplicates**, press **Merge into this** on the existing listing, then **Merge**. The provider's details replace the existing listing's, and they get to maintain it. Tick every checklist item first.

### Review held edits

On **Held edits**, each card shows the old value crossed out and the new one.

- For a provider's edit, press **Approve** or **Refuse**.
- When a data source disagrees with the provider, press **Use the source's value** or **Keep the provider's**.

### Look after a live listing

On **Live listings**, filter with **All**, **Live**, **Hidden** or **Inactive**, or search. Press a listing to open it. With change access you can edit it directly: your changes publish at once and appear under **History**, where each one has a **Revert** button.

**Who manages it** lists the provider accounts. On a request's page, **I called and confirmed** verifies a manager, and **Add someone by account email** adds one (they start unverified).

### Hide a listing

Hide a listing when it must come off the site now, for example a hijacked account or a program that closed.

1. Open it from **Live listings** and press **Hide now**.
2. Say **Why** (this goes in its history), then press **Hide**.

It comes off search, its own page and the local events calendar at once. Its provider can't change it while it's hidden.

### Put a hidden listing back

Press **Put back on the site**. This is the only way a hidden listing comes back. Data refreshes leave hidden listings alone, and so should you: don't use **Revert** on a hidden listing's approval entry. That changes it from hidden to inactive, so it no longer counts as hidden.

### Delete a listing

**Delete** only appears for listings a provider submitted, and can't be undone. Its posted dates, held edits and provider access go with it. A listing from another source can only be hidden, because that source would bring it back.

## Chatbot settings

Page: https://schoolz.sitenaut.com/admin/chatbot. You need **Chatbot settings** (view) to look and (change) to edit or compare.

### Change the assistant's model

Under **Live settings** there are two columns, set separately on purpose:

- **Anonymous visitors**: people who aren't signed in. The assistant only uses public information.
- **Signed-in users**: these conversations include a family's children's names, grades and schedules.

For each, pick the **Provider**, **Model** and optionally an **Escalation model** (used for questions that look complicated). Press **Save all changes**. It takes effect within about 30 seconds.

Choosing a provider other than Anthropic for **Signed-in users** sends children's data to that provider. Only do it on a paid plan whose terms don't allow training on your data.

**Prices** only feeds cost estimates in **Compare**.

### Compare models

Under **Compare**, type a **Question**, set up to three columns (**Add a column**), and press **Run compare**. Each run costs real money. **Ask as me (signed in)** asks as you, which sends your own children's data to every provider compared.

## Data audit

Page: https://schoolz.sitenaut.com/admin/audit (the **Audit** tab). You need **Data audit** (view).

The data audit shows how current schoolz's copy of each school's information is. There's also a public version at https://schoolz.sitenaut.com/audit.

- **By school** shows a grid of schools against data points. **By data point** turns it around.
- Each cell is **Current**, **Stale**, **Failing**, **Not collecting** or **Not applicable** (left out of the score). **Compliant** is the share of applicable data points that are current.
- Select any cell to see **Why**, **Last good data**, **Collected by** and **Next step**.
- **Download CSV** downloads the grid. **Missing-data report** makes a printable list of gaps to share with a district.

With **Data audit** (change) you also get:

- an **Internal** / **As the district sees it** switch for the wording;
- **Run scan now** on a cell, and **Run all scans** on a school's page;
- **Edit source**, which takes you to where that data comes from (you need that area's permission too);
- **Mark as not published**, for when the school simply doesn't publish that information. It still counts as not collecting, but the district report says it isn't published instead of asking for a source. **Undo not published** reverses it.

## Import/export

Page: https://schoolz.sitenaut.com/admin/config

This copies the whole school setup (districts, schools, newsletter links, bell schedules, before- and after-school care details) between copies of schoolz. It never includes accounts, children or Gmail connections.

- **Export & download** needs **Export config** (view).
- **Import into this environment** needs **Import config** (change), marked **Powerful**: an import can change everything above. Choose the **Exported JSON file** or paste it under **Or paste it directly**, then press **Import**. Importing the same file twice only updates what changed.

Imports are how new districts are added. Leave them to the owner unless you've been asked.

## Users and roles

Page: https://schoolz.sitenaut.com/admin/users. Super admins only.

### Create a role

1. Under **Roles**, press **New role**.
2. Give it a **Name** and, if you like, a **Description**.
3. Tick what it may do. **Can view** permissions let people look and change nothing. **Can change** permissions let them create, edit and delete, and include view access for the same area.
4. Press **Save**.

To change a role later, press **Edit** on it. **Delete** removes it, and everyone who had it loses that access immediately.

### Give someone a role

1. Under **People**, find them with **Search email or username**, or filter (for example **Any admin access** or **No admin access**).
2. Press **Roles** on their row, tick the roles, and press **Save**.

It applies on their next action.

### Make or remove a super admin

Press **Make super admin** or **Remove super admin** on their row and confirm. A super admin gets every permission and can manage other admins, so give it sparingly. Nobody can remove their own super admin access, so there's always at least one.

## API keys

Page: https://schoolz.sitenaut.com/admin/api-keys. Super admins only.

An API key lets a script or coding agent make admin changes on the live site, where signing in can't be scripted. This is the approved route for admin changes on the live site that have no button. A key:

- acts as the super admin who made it, limited to the permissions ticked;
- can never manage users, roles or other keys, see anyone's children, or change an account.

### Approve a key request from a script

This is the usual way to get a key. The person running the script gets a code and a link that starts https://schoolz.sitenaut.com/admin/api-keys/approve?code=.

1. Open the link while signed in as a super admin. The page is **Approve API key**.
2. Check that the **Code** matches the code the script printed. Only approve if you started this yourself in the last few minutes.
3. Under **What it may do**, check the **Key name**, **Expires** and permissions. Press **Change** to adjust the permissions.
4. Press **Approve**, or **Deny**.

The key goes straight to the script; this page never shows it. The page then says when the script has collected it. A request expires after 10 minutes.

### Make a key by hand

Press **New key**, set the **Name** and **Expires** (**30 days**, **90 days**, **1 year** or **Never**), tick permissions (**Reset to onboarding** restores the usual set), and press **Create key**. **Copy your key now**: it's the only time it's shown.

### Change or revoke a key

**Edit** changes its name and permissions; they apply on its next use. **Revoke** stops it on its next use and can't be undone.

## Connected apps

Page: https://schoolz.sitenaut.com/admin/connected-apps. Super admins only, and marked **Experimental**.

A connected app reads **your own** family through **Your family's feed**: your children's first names, their schools, school days and schedules, school events and newsletter items, schoolwork and grades. It can't see anything else or change anything.

### Connect an app

1. Start the connection in the app. It shows a code and a link.
2. Open the link. The page is **Connect an app**.
3. Check that the **Code** matches what the app shows. Approving connects the family of whoever approves, so only approve a request you started yourself.
4. Press **Connect**, or **Cancel**.

To stop an app, press **Disconnect** on its row. It happens at once, without asking you to confirm.

## Secret access

Page: https://schoolz.sitenaut.com/admin/secret-requests. Super admins only.

When a script needs the live site's secrets (passwords and keys kept in a vault), it must ask first. Each request says why, the exact command it will run, and which secrets it needs. Nothing here ever shows a secret's value.

### Approve a secret request

1. Open the link the script printed (it starts https://schoolz.sitenaut.com/admin/secret-requests/approve?code=), or press **Review** on a **Waiting** row.
2. On **Approve secret access**, check the **Code**, **Why**, **Will run**, **Secrets**, **From** and **IP**. Only approve if you started this yourself in the last few minutes.
3. Press **Approve** or **Deny**.

An approval lets exactly that command read exactly those secrets, once, within a few minutes. A request expires after 10 minutes. The list shows each request as **Waiting**, **Approved, not used yet**, **Used**, **Denied** or **Expired**, and who answered it.

## Audit log and data audit

These are two different things with similar names.

- **Audit log** (https://schoolz.sitenaut.com/admin/audit-log, super admins only) is the security record: who signed in, and who changed access, roles, API keys, secret access, Gmail connections, email scanners, Localz review decisions and chatbot settings. Entries can't be edited or deleted, by anyone. Filter by kind (**Sign-ins**, **Roles**, **API keys** and so on) and by outcome (**Any outcome**, **Refused**, **Failed**). Press **Load older** for more. Addresses are stored as codes, not as IP addresses.
- **Audit** (the data audit, above) is about how current each school's information is.

## Fix wrong information on a school page

Most of a school page is read from the school's or district's own sources by scans. If the source is wrong, schoolz will be too, so start there.

1. **Find where it came from.** Open **Audit**, press the school, and look at the data point. **Collected by** names the scan and **Next step** says what would fix a gap.
2. **The school has fixed its own site, or the scan missed an update.** Re-run the scan: **Run scan now** in the data audit, or **Run now** on **Scans**. Then check the school page.
3. **Hours or bell schedule.** Edit them on the school page (see "Schools and districts").
4. **An item that came from a submission.** Open it in **Submissions**. Press **Edit** on the item (saving changes what the public sees) or **Unpublish** it.
5. **You have a flyer or newsletter with the right version.** Add it with **Add one** in **Submissions**, read it, and when an item says it's already on the calendar that day, press **Replace that one with this** before you publish.
6. **A newsletter is missing items.** Press **Run now** on it in **Newsletters**. Only if items are still missing, use **Force re-extract every block**.
7. **The school doesn't publish it at all.** Use **Mark as not published** in the data audit.
8. **Anything else** (a website address, a school's short name, removing an item a scan put there): there's no button for it. Ask a super admin. On the live site these changes go through an API key, never by connecting to the database directly.

## Rules that protect families

These come straight from how schoolz is built. Follow them every time.

- **Never keep anything from a scanned email except newsletter links.** Scanners keep only allowed newsletter links, never an email's text, subject or sender. Don't copy email content anywhere else either. Keep each scanner's **From contains** and **Subject contains** narrow, so it only reads school mail.
- **Family data stays inside schoolz.** Support logs name children and their class pages. Localz contact details and confidential addresses are for checking only. The upload log shows real IP addresses. Don't paste any of this into a chat, a document or anywhere public, including the schoolz project on GitHub, which anyone can read.
- **Be careful where children's data goes.** The **Signed-in users** chatbot provider and **Ask as me (signed in)** both send children's data to an AI provider.
- **Hidden listings stay hidden.** Only **Put back on the site** brings one back. Don't use **Revert** on a hidden listing's history to change it.
- **Pause, don't delete, a local events scan.** Deleting one, or removing a source from its settings, deletes that source's events.
- **Don't re-extract a newsletter that was read correctly.** It makes duplicate items.
- **Only approve requests you started yourself.** That goes for API keys, connected apps and secret access. Check that the code matches.
- **Change the live site only through the admin pages or an API key.** Never connect to the database directly.

## Permission reference

What each on-screen permission is called in the code, for when someone asks for a key name.

| On-screen label | Group | Key | Where it's used |
| --- | --- | --- | --- |
| Contact inbox | Can view | `inbox.view` | **Inbox** tab |
| Scheduled scans | Can view | `scans.view` | **Scans** tab, **Scan health** on **Overview** |
| Gmail & email scanners | Can view | `email.view` | **Email scanner** tab |
| Community submissions | Can view | `submissions.view` | **Submissions** tab |
| Analytics & survey | Can view | `analytics.view` | **Overview** tab |
| Chatbot settings | Can view | `chatbot.view` | **Chatbot** tab |
| Kids view admin | Can view | `kids.view` | No admin screen uses it yet |
| Backpack Capture support | Can view | `support.view` | **Support** tab, **Open update log** in **Inbox** |
| Export config | Can view | `config.view` | **Import/export** tab (export) |
| Data audit | Can view | `audit.view` | **Audit** tab |
| Localz provider listings | Can view | `resources.view` | **Localz** tab |
| Data checks | Can view | `checks.view` | **Checks** tab |
| Schools & districts | Can change | `schools.manage` | School pages: hours, **Add a school** |
| Newsletters | Can change | `newsletters.manage` | **Newsletters** tab |
| Scheduled scans | Can change | `scans.manage` | Run, pause, edit and delete scans |
| Gmail & email scanners | Can change | `email.manage` | Connect inboxes, manage scanners |
| Contact inbox | Can change | `inbox.manage` | **Mark unread**, **Delete** in **Inbox** |
| Community submissions | Can change | `submissions.manage` | Read, publish, reject and delete submissions |
| Chatbot settings | Can change | `chatbot.manage` | **Save all changes**, **Compare** |
| Data audit | Can change | `audit.manage` | Run scans and mark not published from the audit |
| Localz provider listings | Can change | `resources.manage` | Approve, merge, reject, hide, edit and revert listings |
| Data checks | Can change | `checks.manage` | Test and save an answer to a check, or say it couldn't be found. Opening, approving, undoing and closing a check need **Schools & districts** |
| Seasonal guides | Can change | `seasonal.manage` | No admin screen uses it yet |
| Import config (**Powerful**) | Can change | `config.manage` | **Import/export** tab (import) |

Super admin isn't on this list. It's set per person in **Users & roles** and can't be part of a role.
