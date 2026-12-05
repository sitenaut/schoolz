# Backpack Capture

Backpack Capture is a free Chrome extension that brings your child's homework and grades into schoolz. It reads your child's Google Classroom, and your district's Genesis parent portal if it uses one, in your own Chrome on your own computer. Then it sends those pages to schoolz, where they show up in Gradez (see [gradez.md](gradez.md)).

## Why use it

Schools don't give parents a simple way to see everything that's due in one place. Classroom has the assignments. Genesis has the grades. Your child may have several Google accounts, and you may have several children.

Backpack Capture reads those pages for you, the same pages you would see if you opened them yourself. You press one button, or let it run on its own every few hours. Then schoolz shows what's due, what's missing and what's done, for every child.

You never type a school password into schoolz. You sign in to Google and Genesis yourself, in your own Chrome.

## What you need

- **Chrome on a computer.** Windows, Mac, Linux or a Chromebook, with Chrome 116 or newer. It doesn't work on a phone or tablet.
- **A schoolz account with your child added on My family.** Use your child's first and last name the way the school has them. Backpack Capture finds your child's Google account and Genesis record by name. See [accounts-and-family.md](accounts-and-family.md) for how to add a child.
- **Your child's school Google account signed in to that Chrome**, for Google Classroom. To add it:
  1. Open https://classroom.google.com.
  2. Click your picture at the top right of the page. Use the picture on the page, not Chrome's own profile button.
  3. Choose **Add another account** and sign in as your child.

  Do this for each child. Your own Google account can stay signed in too. Backpack Capture leaves it alone.
- **Your own Genesis parent login**, if your district uses Genesis. You sign in to Genesis yourself in that Chrome, the way you usually do.

## Install it

1. Open Backpack Capture in the Chrome Web Store: https://chromewebstore.google.com/detail/backpack-capture/imjhghdlhjgoeghhgafdpclapkjcnfbe
2. Add it to Chrome. Chrome asks you to confirm, and lists what the extension can read.
3. Click the Backpack Capture icon in Chrome's toolbar. If you don't see it, look in Chrome's extensions menu (the puzzle piece) and pin it.

Backpack Capture opens in a panel on the side of the Chrome window. The panel stays open while you move between tabs. Click the icon again whenever you want it.

## Connect it to schoolz

You do this once on each computer.

1. In the Backpack Capture panel, press **Connect to schoolz**.
2. A schoolz tab opens, called "Connect this computer". If schoolz asks you to sign in, sign in the way you always do.
3. The panel says **Finish in the schoolz tab** and shows a code. Check that the schoolz page shows the same code.
4. Press **Connect** on the schoolz page.

The schoolz tab closes by itself, and you're back on the tab you started from. The panel now shows a **schoolz** card with your children's names and a big **Update schoolz** button.

Good to know:

- Only press **Connect** if you just pressed **Connect to schoolz** yourself. If someone sent you the link, press **Cancel**.
- If schoolz says the request came from a different internet connection, type the code from the panel into the box on the schoolz page, then press **Connect**.
- The code runs out after 10 minutes. If it does, the panel says "That code ran out. Press Connect to schoolz again."
- The connection can send pages to schoolz and see your children's names. It can't do anything else on your account.
- **Other ways to sign in** offers **Sign in with Google** and **Sign in with email** inside the panel. **Connect to schoolz** works however you sign in to schoolz, and with it you never type a password into the extension. (**Sign in with email** does take your schoolz password in the panel.)

If the panel says **No children on this schoolz account**, add your children on My family first. Press **Open schoolz** to go there. If you use a different schoolz account, press **Sign out** and connect that one instead.

## Let it read Genesis

Skip this if your district doesn't use Genesis.

Backpack Capture reads only the one Genesis site you allow. If schoolz knows your district's Genesis address, the panel asks "Read grades from Genesis too?":

1. Press **Allow Genesis**.
2. Chrome asks whether Backpack Capture may read that one site. Say yes.

If the panel doesn't ask, open your district's Genesis parent portal in a tab. Click the Backpack Capture icon while that tab is in front. The panel asks "Read grades from this Genesis?" Press **Allow this Genesis site**, and say yes when Chrome asks.

Don't want Genesis read? Press **Don't read Genesis**.

## Run an update

1. Press **Update schoolz**.
2. A new tab opens next to the one you're on, with a red bar across the top that says Backpack Capture is updating schoolz. Genesis is read in that tab in the background, so you can keep working in yours.
3. For Google Classroom the tab comes to the front. **Leave it open and in front until it closes.** Chrome doesn't load Classroom in a tab it isn't showing, so if you switch to another tab or minimize the window, the update waits until you bring it back.
4. The tab closes by itself when it's done, and you're back on the tab you started from. That's usually a few minutes. With many classes it can take longer.

What it does, in order:

- **Genesis first**, if you allowed it. For each child on your schoolz account whose name Genesis lists, it reads the Grade Summary, the assignments for this marking period and the one before, and each class's summary. A child in your Genesis account who isn't on schoolz is never opened.
- **Then Google Classroom.** It looks at each Google account signed in to that Chrome, one at a time. For each account that belongs to one of your children, it reads every class's Classwork and the assignments in it. Any other account is left alone.
- **Then it sends** what's new to schoolz.

While it runs, the panel says **Updating…**, what it's doing, and how far along it is (for example, "Class 2 of 7"). You'll also see:

- **Show the update tab**, to bring the tab back to the front.
- **Stop**, to end the update early. The red bar in the tab has a **Stop** button too. Whatever it already read is still sent.
- **Waiting for its tab**, if another tab is in front of it during Classroom, or its window is covered or minimized. Bring it to the front and the update carries on.

### If it needs you

The update tab may ask you something; it comes to the front when it does. It waits up to 10 minutes for an answer.

- **Genesis is asking for a sign-in.** Press **Sign in to Genesis** and sign in on Genesis's own page. The update carries on by itself afterwards. Or press **Skip Genesis this time**.
- **Google is asking for a sign-in.** Google wants a sign-in for one of the accounts in this Chrome. Choose:
  - **Sign in**, if it's one of your children's school accounts. Sign in as your child on Google's page. The update carries on by itself.
  - **Skip this account**, to leave it and look at the next one.
  - **That's all the accounts**, if every account your children use is already signed in. You won't be asked about this one again.

You sign in on Google's and your district's own pages. Backpack Capture doesn't see those passwords.

If Backpack Capture can't tell whose Google account it found, the panel asks **Whose Google Classroom is this?** Press your child's name, or **Not my child's**. It remembers your answer on this computer.

### When it's done

The tab closes, and the panel says **Sending to schoolz…** for a moment. Then it shows something like:

- "Update finished at 2:14 PM"
- "Last sent to schoolz: 2:14 PM (12 pages)"

It may add:

- "Something needs a look - see My family on schoolz." Press it to open My family, where the problems are listed.
- "Not set up in this Chrome yet: (your child's name)." That child's school Google account isn't signed in to this Chrome. Add it (see [What you need](#what-you-need)), then press **Update schoolz** again.

Press **What happened** to see each step of the last update in plain words.

The schoolwork now shows in Gradez. At the top of Gradez, a button says when it last arrived, such as **Updated 5 min ago**.

## Automatic updates

Tick **Keep updating every 4 hours** in the panel, and Backpack Capture updates schoolz on its own.

- It runs while Chrome is open and the computer is awake.
- It never runs between 10pm and 6am.
- Each time, it opens a tab of its own: Genesis is read in the background, then the tab comes to the front for Classroom for a few minutes and closes by itself. Leave it on screen until it does.
- If the computer was asleep when an update was due, it runs within the hour after the computer wakes up.
- It doesn't start while you're capturing pages by hand (see [Questions](#questions)).

Nobody is there to answer questions during an automatic update, so it never asks them:

- **It never signs in to Google for you.** If your child's Google sign-in runs out, that child's pages aren't read. schoolz sends you a notification ("Backpack Capture needs sign-in"), and Gradez shows a note at the top. Sign in to Classroom again in that Chrome. The next update picks up by itself, and the notification clears after an update that works.
- **Genesis signs you out after a while**, so automatic updates often find it signed out. When that happens, the update skips Genesis and reads Classroom. Grades come in the next time you press **Update schoolz** yourself and sign in when asked.

To stop automatic updates, untick **Keep updating every 4 hours**.

## When something goes wrong

### In the panel

If an update can't start, the panel says **Couldn't update** and why:

- "Sign in to schoolz again first." Press **Connect to schoolz** again.
- "Couldn't reach schoolz. Check the internet connection and try again."
- "Add your children on schoolz first."
- "Finish the capture you started under More first."
- "An update is already running."

If an update ran into trouble, the panel says "Something needs a look - see My family on schoolz." The details are on schoolz, not in the panel.

### On My family

When the last update ran into trouble, My family shows a card that starts "Backpack Capture last sent schoolwork…" and lists what needs your attention, in plain sentences. For example:

- Google asked to sign in to your child's account again. Sign in, then press **Update schoolz**.
- Your child's Google account wasn't in this Chrome this time, though it was before. Check it's still signed in.
- The update stopped early because its tab was closed. Press **Update schoolz** and leave the tab open until it closes by itself.
- None of the children in Genesis matched a child on schoolz by first and last name. Check your child's name on My family matches the school's.
- Genesis wasn't read because this browser hasn't been allowed to read it yet. Open Backpack Capture and press **Allow Genesis**.

### Report a problem

If something still looks wrong, tell the schoolz team:

1. Press **Report a problem**. It's on that card on My family. It's also always in Gradez: press the **Updated …** button at the top to open **About this data**.
2. Under **What went wrong? (optional)**, describe what happened.
3. Press **Send to schoolz**.

You'll see "Reported to the schoolz team" with a reference code. They reply by email. The report includes your note, your account's email address and the log from your last update.

### About the update log

There's no button for sending logs. When each update finishes, Backpack Capture sends schoolz a short log of what it did, so a problem can be looked into without you having to collect anything. The log says which pages it opened, where it stopped and how many pages it sent. It doesn't include what was on the pages, apart from, sometimes, the name of the class where an update stopped early. The last line of **What happened** shows the log's reference code, which you can quote if you write to the schoolz team.

## Disconnect or remove it

- **Stop automatic updates:** untick **Keep updating every 4 hours**.
- **Disconnect this computer:** in the panel, press **More**, then **Sign out** near the bottom. This also removes the computer's connection from your schoolz account.
- **Disconnect from schoolz instead:** go to **Account**, then **Security**. Under **Backpack Capture**, press **Disconnect** next to the computer.
- **Stop reading Genesis:** take back the site on Chrome's own page for the extension.
- **Delete pages saved on this computer:** press **More**, then **Clear all**.
- **Remove the extension:** remove it from Chrome like any other extension. That deletes everything it kept on this computer. It doesn't disconnect the computer from schoolz, so also press **Disconnect** under **Account**, then **Security**.

Pages already sent stay in your child's schoolz record. Deleting your schoolz account deletes the pages you sent (see [accounts-and-family.md](accounts-and-family.md)).

## Privacy in plain words

- **It reads only Google Classroom, the one Genesis site you allow, and Canvas when you ask it to on a Canvas tab.** Chrome enforces this. It can't see the rest of your browsing.
- **It reads nothing until you ask.** That means pressing a button such as **Update schoolz** or **Start capture**, or an automatic update you turned on.
- **It reads what's on the page**: assignments, due dates, grades, and whatever else the page shows, such as the name and email of the Google account it's signed in as. It leaves out pictures, scripts and styling.
- **An update reads only your children's accounts.** When it finds a Google account that isn't one of your children's, it doesn't read that account's classes, and it deletes that account's page from your computer right away, without sending it. In Genesis, it opens only the children whose names match a child on your schoolz account.
- **It doesn't read cookies, and it doesn't see the passwords you type into Google or Genesis.** It never signs in to Google. It signs in to Genesis only if you set up the optional Genesis sign-in helper, a separate program for Windows computers that use 1Password.
- **On schoolz,** your child's schoolwork is seen by you, every other guardian linked to that child, and your child if they have their own schoolz login. Update logs are deleted once they're 30 days old (90 days after you report a problem), the next time any update log arrives, and only the schoolz team members who help with Backpack Capture can read them.
- **On your computer,** pages already sent are cleared at the start of the next update.
- **No ads and no analytics.** Besides your children's pages, the only thing it sends schoolz is the update log described above.

The full privacy policy for the extension is at https://schoolz.sitenaut.com/backpack-capture/privacy. For schoolz itself, see [privacy.md](privacy.md).

## Questions

**Does it work on my phone or iPad?**
No. It needs Chrome on a computer. Once schoolwork is in schoolz, you can see it in Gradez on any device.

**Does my computer have to stay on?**
Only for automatic updates. Otherwise, press **Update schoolz** whenever you want fresh schoolwork.

**I have more than one child. Do I need more than one computer?**
No. Sign each child's school Google account in to the same Chrome. One update reads every child and files each page under the right child.

**Can the other parent see it too?**
Yes. Every guardian linked to your child on schoolz sees the same schoolwork. Only one computer needs to run updates.

**Will it turn in work or change anything at school?**
No. It only reads pages. It never turns in work or sends messages in Classroom or Genesis.

**Why does its tab come to the front?**
Classroom loads a class's list as the page scrolls, and Chrome doesn't draw a tab that's in the background, so the list would stop at its first few items. In front, it sees every class, and you can answer if Google asks for a sign-in. Genesis pages arrive complete, so Genesis is read with the tab in the background.

**What's under More?**
Extra tools. **Start capture** saves pages as you browse them, for pages the update doesn't read yet, such as the Genesis schedule. Press **Start capture**, open the pages, press **End capture**, then press **Send to schoolz**. **Export capture** saves the pages to a file on your computer instead.

**What's the Canvas card?**
It's for a college student's own Canvas. On a Canvas tab, **Save my Canvas work** saves your courses and assignments to a file on your computer. It doesn't go to schoolz. The sign-in check on that card (**Check every 30 minutes** or **Check every 4 hours**) only measures how long Canvas keeps you signed in.

**Is it made by Google or my school district?**
No. It isn't affiliated with Google, Genesis, Canvas, or any school or district.

More questions about schoolz: [faq.md](faq.md).
