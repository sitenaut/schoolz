# Privacy, in plain words

What schoolz keeps about you, what it doesn't, and how to turn analytics off.

This page is a summary. The privacy page at https://schoolz.sitenaut.com/privacy (**Privacy & cookies** at the bottom of every page) is the authority. If anything here seems to say something different, the privacy page is right.

## The short version

- You don't need an account to use most of schoolz.
- No advertising, no ad tracking, and no selling or sharing your data with advertisers or data brokers.
- Your children's information never goes into analytics.
- You can turn Google Analytics off for your device with one tap on the privacy page.
- schoolz doesn't send newsletters or alerts by email.

## What's public

Schools, districts, the calendar, newsletters, lunch menus, the staff directory, local events and Localz are public, with no login. This is information schools, districts and local organizations already publish.

A child's record is never public. It's shared only with the guardians linked to that child.

## What's kept on your phone or computer

Some things are saved only in your browser, so schoolz works without an account:

- **The schools you picked**, and which ones you're showing or hiding. That way the home page, Calendar and Lunch remember them.
- **Your theme** (light or dark) and **your language**.
- **The place and distance you choose on Local events.** schoolz only asks for your device's location if you tap "Use my current location". See the privacy page for how that location is rounded and used.
- **Your location and answers in Localz.** The privacy page explains these in detail; see also [localz.md](localz.md).
- **A sign-in token**, if you have an account. Our sign-in provider, Supabase, sets it. Anonymous visitors don't get one.

To remove everything schoolz keeps on a device, clear your browser's storage for the site.

## Analytics: what's measured

schoolz measures how the site is used in three ways.

1. **Performance and error data**: page load times, which pages are used, and errors. It goes to Grafana Cloud, schoolz's monitoring provider. It's tied to a random session for that visit, never to your name, email or children. Sign-in tokens, invite links and other sensitive parts of web addresses are removed before anything is sent.
2. **A visit count**: one number per page, per day, per source, like "facebook". The privacy page calls it "a running tally, not a record of you". There's no ID, no IP address, no profile and no cookie.
3. **Google Analytics**: which pages are viewed and which buttons are pressed (always with a cleaned-up page address: no search terms, invite links or tracking codes), the type of device, the approximate area, whether you're signed in, how many schools you picked, the town, school district and type of the first one, which schools' pages and home page cards were shown, and how you got to schoolz. Advertising features and Google signals are off. Google Analytics uses a first-party cookie.

### Turn Google Analytics off

1. Go to https://schoolz.sitenaut.com/privacy.
2. Find the Google Analytics row, under "Anonymous measurement".
3. Tap **turn analytics off for this device**. The page then says "(currently off)".

To turn it back on, tap **turn analytics back on for this device**. The setting covers this browser on this device. Do it again on each phone or computer you use.

### Why there's no cookie pop-up

The only thing schoolz uses that isn't essential is Google Analytics, with advertising turned off. So instead of a pop-up, the privacy page explains exactly what's collected and gives you the switch above. The privacy page says that if this ever changes (for example, ads or analytics that identifies you), a real consent choice will come with it.

## Children's information and analytics

- Google gets no name, email or account number. If you're signed in with children linked, your schools start with your children's, so Google learns the town and district of their school, but not who you or they are. Personal pages are reported only by their section, never with anything on them.
- Gradez, the page with your child's schoolwork, loads no Google Analytics and sends no performance data.
- Localz pages send Google nothing, even if an earlier page in the same visit loaded Google Analytics.
- Grafana Cloud gets no account data, no schoolwork and no chat messages.

## If you have an account

An account is optional. If you make one, schoolz keeps:

- **Your account details**: email and username.
- **Your children**: name, student ID and school, and your guardian invites. A child's record is shared only with the guardians linked to it. If two guardians add the same child, every linked guardian is told.
- **Your child's schoolwork in Gradez**, but only if you publish it from the Backpack Capture browser extension. It's read by schoolz's own code, not an AI service. See [backpack-capture.md](backpack-capture.md).
- **Things you add about your child's classes**, like specials days and late-work policies. These are shared with every guardian linked to that child.
- **Your own preferences**, like renamed or recolored classes and "I've paid this" ticks. These stay with your account. Other guardians of the same child don't see them.
- **Your sign-ins to our other sites**, like Localz: which site, the kind of device, and when. Each one works only for that site and can't see your children or their schoolwork.
- **Saved Localz answers**, only if you choose to save them. They're encrypted and only you can see them.

To delete your account, go to **Account**, then **Security**, then **Delete this account**. That removes your login, your links to your children, your invites, notifications, preferences, saved Localz answers and consent records, and the Backpack Capture pages you published. A child's record and schoolwork stay for any other guardian still linked to them. If you were the last one, email schoolz (the address is on the privacy page) and they'll delete the child's record too. More in [accounts-and-family.md](accounts-and-family.md).

## Things you choose to send

- **Chat messages**: sent to schoolz's AI provider to get an answer, and not saved by schoolz. See [chat-assistant.md](chat-assistant.md).
- **The contact form**: your message, plus your name and email if you give them. Both are optional.
- **The survey**: your answers, and your name and email only if you give them. Your email is never shared with the district. Your comments may be quoted to the district without your name, unless you tick **You can use my name**.
- **The upload form**: see the next section. It's the one form where schoolz keeps your real IP address.

## How IP addresses are kept

Your IP address is the number your internet connection uses online.

- **Your real IP address is kept only when you send something through the upload form** (https://schoolz.sitenaut.com/upload), **or ask the chat assistant to send us a link for you.** Just visiting that page, or chatting, doesn't record it. schoolz then also keeps which browser sent it, the page it came from, the date and time, and a fingerprint of the file. The record stays even if the upload is deleted. It's there to protect the families who use the site. Separately, like most web servers, ours logs each page your browser loads, with your IP address, in our web host's (Fly.io's) logs. The site also counts recent requests from each IP address, so one connection can't overload it; that count is only in memory, is gone within minutes and is never saved.
- **In some other places, schoolz keeps a code made from your IP address instead of the address itself**: survey responses, the security record of sign-ins and account changes, counting chat messages to stop flooding (deleted after a day), and connecting a computer to Backpack Capture (deleted a day after the request runs out).
- **The code can be turned back into the address.** The people who run schoolz do that only to deal with illegal content or abuse of the site, or when the law requires it.

Don't upload, post or send anything illegal anywhere on schoolz or Localz. If you do, it will be removed and reported to law enforcement, together with your IP address. Material that exploits children is also reported to the National Center for Missing & Exploited Children.

## Where AI is used

schoolz uses Anthropic's Claude for the chat assistant (the people who run schoolz can switch it to Google's Gemini, DeepSeek or Alibaba Cloud's Qwen), and to:

- read public school newsletters, calendars and flyers
- translate public school content into Spanish, Chinese, Korean and Hindi
- read who a Localz listing serves
- run three helpers in Gradez, which send as little as they can

Your Localz answers and your location never go to an AI service.

## Email from schoolz

schoolz doesn't send newsletters or alerts. Sign-in emails come from Supabase, the sign-in provider. If you list a program on Localz, you'll also get emails about your listing (see [localz-providers.md](localz-providers.md)).

## Backups

All of schoolz's stored data is backed up every night, and each backup is encrypted. Daily backups are kept for 35 days, and the first-of-the-month backup for 400 days. So something you delete can survive in an encrypted backup for up to about 13 months. Backups are only used to recover from a failure.

## Who else is involved

The privacy page lists these companies and what each one does:

- **Supabase**: sign-in, and stores schoolz's data.
- **Fly.io**: hosts the website.
- **Anthropic**: the AI service. Google (Gemini), DeepSeek or Alibaba Cloud (Qwen) only if the chat assistant is switched to one of them.
- **Google (Gmail)**: sends sign-in mail and the Localz emails.
- **Google Analytics**: the usage statistics above.
- **Grafana Cloud**: performance and error data.
- **Cloudflare**: stores the encrypted backups, and runs the "are you a person" check on the upload form.
- **GitHub**: runs the nightly backup job.
- **U.S. Census Bureau and OpenStreetMap**: only an address or ZIP code you type on the Local events page, to find it on the map.

## Your choices and rights

- Clear your browser's storage to remove everything kept on your device.
- Turn Google Analytics off on the privacy page.
- Remove a child from your account, or delete your whole account (see above).
- To see what schoolz holds about you, correct it, or ask for it to be deleted, email the address on the privacy page.

## Questions

**Do I have to accept cookies?**
No. There's no pop-up. Google Analytics uses one cookie, and you can turn it off on the privacy page.

**Does Google see my child's name or grades?**
No. Google gets no child information. Gradez, where schoolwork is shown, doesn't load Google Analytics at all.

**Does schoolz sell my data?**
No. No selling or sharing with advertisers or data brokers, and no ads.

**Does schoolz know which schools I picked?**
Your picks are saved in your browser, not in an account. Google Analytics is told the town and school district of the schools you picked, and which schools' pages and cards were shown. You can turn that off on the privacy page.

**Is my chat saved?**
Not by schoolz. Your messages go to the AI provider to get an answer. See [chat-assistant.md](chat-assistant.md).
