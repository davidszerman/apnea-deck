# Apnea Deck

**English** · [Français](README.fr.md)

A poolside companion for freediving instructors: plan a pool session, run it from your phone at the edge of the pool, and keep a record of what was actually done.

> Available in English and French. The language follows the browser and can be changed in the settings.

## Demo

**[Try the demo](https://davidszerman.github.io/apnea-deck/)**, in English, with fictitious sessions. Everything stays in your browser, and your changes are erased every day at 1 am, Paris time. Do not enter names or health information.

It runs without a server, so it does not show accounts, public sessions, earlier versions or the student display on another screen.

## Screenshots

Taken in English with the fictitious sessions of the demo.

| Home page | A session | Breath-hold | Recovery |
|---|---|---|---|
| <img src="docs/screenshots/home.png" width="200" alt="Home page: today's session in a frame, the next ones, and three tabs at the bottom"> | <img src="docs/screenshots/session.png" width="200" alt="Session page: edit, print and other actions, the time slot, each exercise with its start time, and the start button always in sight at the bottom"> | <img src="docs/screenshots/breath-hold.png" width="200" alt="Poolside mode: blue timer during a breath-hold, with the safety instruction in red above it"> | <img src="docs/screenshots/recovery.png" width="200" alt="Poolside mode: green timer during a recovery, with the next breath-hold announced"> |

On a computer, the list stays beside the open session:

<img src="docs/screenshots/computer.png" width="840" alt="Wide window: menu on the left, list of sessions, and the open session with its times and the start button">

The programme page of the printed sheet, which is followed by the safety page:

<img src="docs/screenshots/printed-sheet.png" width="840" alt="Printed sheet in landscape: a table of the exercises with the safety advice, times and durations">

## Features

- **Session planning**: static or dynamic session, start and end times, automatic timing of each phase, instructor name. On the session page, tap an exercise to read its instructions and its timer.
- **Schedule and history**: give a session an optional date, see what is coming up and what has been done. A finished session is marked as done.
- **Poolside mode**: large display, current phase, and how far ahead or behind schedule you are. Any step can be skipped.
- **Student display**: the exercise, its safety instructions and the timer in very large type, on the same device or on a tablet that scans a QR code. It controls nothing, and removes the timer when the link with the phone is lost or an incident is reported.
- **Catching up a delay**: from 5 minutes late, the app suggests what to shorten or skip, and a tap can be undone. Warm-ups, recoveries, introductions, conclusions and the sets of a timer are never touched.
- **Timers**: fixed departures, distances for dynamic, recoveries in time or in counted breaths, sets with their own duration and recovery for each breath-hold, alternating buddy pairs, free timer, and breaks.
- **Static table**: fill a series from a breath-hold and a recovery that gets shorter, in time or in breaths. Its safety instructions are added and can be changed. A very short recovery has to be confirmed: this threshold is a choice of the app, not a federation rule.
- **Estimated duration**: in static, the breath-holds and the recoveries; in dynamic, from the distances, the number of participants and lanes, the average time for 25 m and the start rule. For planning only, never a start signal.
- **Setup time**: added to the duration of every exercise, 2 minutes by default, and counted in the total, the times and the printed sheet. Introductions, conclusions and recoveries have none, and each exercise can have its own value. The session page shows in yellow when less than 10 minutes of the time slot are left, and in red when the exercises do not fit.
- **Beeps and getting ready**: in dynamic, a reminder says that the beep is only for the first diver of each set. Each exercise can leave some time to get ready before the first start.
- **Readable in the water**: blue for a breath-hold, green for a recovery, a yellow frame for the last 10 seconds. The colour stays neutral when the timer counts down to the next start. Without a timer, the time left in the step is shown in large type.
- **Earlier beep**: three short beeps end each countdown. Each session can add one 5 or 10 seconds before the end.
- **Voice announcements**: off by default, set for each session. A voice of the phone announces the starts, the time left and the last set, on top of the beeps. It does not replace supervision.
- **Timer that survives**: it keeps running while the programme is open, and comes back paused, at the same place, if the page reloads.
- **Training cycles**: group sessions towards a goal, and see how many are done and which one is next. A session shows its cycle and its place in it, on its page and on the printed sheet.
- **Cycle templates**: start from a whole cycle, then adapt it. Two cycles of six sessions are provided, “Relaxation and static” and “Technique and dynamic”: proposals to be checked by the instructor, without maximum performance, not a federation programme. Any cycle can be saved as a template, without its dates, group or debriefs.
- **Suggested session**: choose the times and a theme (technique, hypercapnia, relaxation or mixed), and the app puts a session together from the saved exercises, offline and without AI. It always has the introduction, a warm-up and the conclusion, never goes over the time slot and never uses an exam test. The app does not know the group: the instructor reads and adapts it.
- **Templates**: start from a provided session or exercise, or make your own, in the library or from an open session. Any exercise of a session can be copied to the saved exercises. With accounts, administrators and content managers can share templates and exercises with everyone, and change or delete the shared ones.
- **Goals by level**: recall what the supervised level has to reach (distance, series, static, depth) at the top of a session, and those of the session type on the printed sheet. The values of the French federation (FFESSM) are provided; with accounts, an administrator or a content manager can change them and add levels. The text under the goals, which contains a safety message, can be changed or emptied in each session; an administrator or a content manager sets the default one in French and English. The safety page of the printed sheet always keeps its own message.
- **Exercise library**: save your usual exercises, mark them as static, dynamic or both, and reuse them in any session. The pool tests of the FFESSM, AIDA, PADI, CMAS and Molchanovs exams are provided, grouped by federation. The official document in force prevails, and Apnea Deck is not affiliated with any of them. Instructions and safety instructions have separate fields.
- **Favourites and recent**: a star keeps an exercise at the top of the library, followed by the last five picked. With accounts, they follow the person and nobody else sees them.
- **Use count**: how many times each exercise and template was picked, with a sort, to help choose one or find what can be deleted. It starts when this version is installed.
- **Optional debrief**: note what was done, skipped, changed or replaced. The time and exercise of a reported incident are already there, and can be removed.
- **Carry over**: in a cycle, the next session of the same type offers what was skipped, changed or replaced the last time.
- **Season summary**: sessions done from September to August, with the time and the last date of each type of exercise. Past seasons stay available.
- **Calendar**: add a session or a cycle to Google Calendar, or download a file for another calendar.
- **Print and export**: PDF or Word, to bring a paper copy to the pool. The files are in landscape, named with the date and the title, and made on the phone, even offline. The exercises are kept on one page when possible, followed by a safety page with room for notes.
- **Safety page**: its texts can be changed for each session: requirements, advice and notes. Two lines are always printed: never hyperventilate or hold your breath without supervision, and the emergency alert. With accounts, an administrator or a content manager sets the default texts in French and English, after comparing the old and the new ones.
- **Duplicate** an existing session to prepare the next one.
- **Optional accounts**: give each instructor private sessions, debriefs and exercises, protected by a password.
- **Optional OIDC sign-in**: with accounts, use an identity provider such as Authentik in addition to passwords.
- **Public sessions**: with accounts, share a session with everyone. Only its creator can edit it, and other accounts can duplicate it.
- **Optional Claude connector**: with accounts, ask Claude for a session or a whole cycle and find it in the app. Nothing it prepares can be started, printed or shared before an instructor has reviewed it. Off by default.
- **Shared sessions**: with accounts, prepare and run a private session with the instructors you choose, to view or to edit. Each one keeps their own debrief. Two people who change it at the same time lose nothing.
- **Log of changes**: with accounts, administrators and content managers see who changed the shared content, with the text before and after, and the safety instructions first.
- **QR code and link**: open a public session on another phone, without an account.
- **Earlier versions**: bring back a previous version of a session, template, saved exercise, debrief or cycle, or a deleted one.
- **Export and import**: all your data in one file. An import never overwrites anything.
- **Two layouts**: three tabs at the bottom (sessions, library, settings), or a beginner mode that hides cycles and the library. Chosen on each phone, without an account if need be. Nothing is deleted when the layout changes.
- **Computer and large tablet**: from 1,000 pixels wide, the list stays beside the open session, exercise or template, and the edit page has two columns.
- **Back button**: the one of the phone goes back to the previous page. During a session, it never leaves the timer.
- **Dark display**: high contrast, for poorly lit pools. By default it follows the phone, light or dark. “Light” or “Dark” can be chosen on each phone.
- **Text size**: normal, large or very large, chosen on each phone. The live session and the printed sheet do not change.
- **Works offline**: sessions are stored on the phone and synchronised with your server when the network is back.
- **New version message**: an open page offers to reload after an update of the server, never during a session.

## Safety

Apnea Deck is an organisation tool. It does not monitor divers and does not replace a qualified instructor, direct supervision or a rescue plan.

- Never practise breath-holding in water without direct supervision.
- Never hyperventilate before a breath-hold.
- The instructor remains responsible for adapting every session to the group.

## How it works

- A single web page, installable on the phone's home screen with “Install the app”, in the settings.
- A small server written in Python using only the standard library, with a SQLite database.
- Self-hosted with Docker. No third-party service, no tracking. There are two exceptions. The “Google Calendar” button, when tapped, sends the title, the times and the programme of the session to Google. The [Claude connector](#claude-connector), off by default, lets Claude read the content of an account whose owner has allowed it.

**There is no login by default.** Anyone who can reach the address can read and edit the sessions. If that is not what you want, turn on [accounts](#accounts) or put the app behind an authenticating reverse proxy.

The student display on another screen goes through your server. The phone sends the current step every 2 seconds: the exercise, its safety instructions and the timer, never the title, the names, the group or the notes. It is kept in memory only, and erased at the end of the session or after 10 minutes without news. The link holds a random code, and whoever has it can watch but not change anything.

When the same session is edited on two devices, the last version sent wins. The server keeps the 20 previous versions, and the app can restore them. A version is saved at each pause in the changes. A deleted item can be recovered too: by its owner with accounts, by anyone who can reach the address without them. A session [shared with another account](#accounts) follows another rule: nothing is replaced without telling the person.

## Installation

You need Docker with the Compose plugin. These instructions work once the first version has been released.

1. Create a folder with its data directory, owned by the user the app runs as:

   ```sh
   mkdir -p apnea-deck/data && cd apnea-deck
   sudo chown 1000:1000 data
   ```

2. Download [`compose.yaml`](compose.yaml) into this folder.
3. Start it with `docker compose up -d`, then open <http://localhost:8000>.

To use it on a phone, publish it behind a reverse proxy with HTTPS: browsers only allow offline use over HTTPS. Then tap “Install the app” in the settings. On an iPhone, the app shows the steps to follow in Safari.

Everything is stored in `data/apnea-deck.db`. Include this folder in your backups.

Do not copy only `apnea-deck.db` while the app is running: the latest changes may still be in the `apnea-deck.db-wal` file next to it, and would be lost. Use a backup tool that knows SQLite, such as the `.backup` command of `sqlite3`, or stop the app during the copy:

```sh
docker compose stop apnea-deck && cp -a data data-backup-$(date +%F-%H%M) ; docker compose start apnea-deck
```

## Settings

Every setting is optional. [`.env.example`](.env.example) lists them all with example values:

1. Download it next to `compose.yaml`, copy it with `cp .env.example .env`, then protect the copy with `chmod 600 .env`.
2. In `.env`, remove the `# ` in front of the settings you need and set your own values.
3. In `compose.yaml`, uncomment `env_file: .env`, then run `docker compose up -d`.

Settings under `environment:` in `compose.yaml` still work, and win over the same ones in `.env`. Never publish `.env`: it holds passwords.

| Variable | Default | Purpose |
|---|---|---|
| `APNEA_DECK_PORT` | `8000` | Port inside the container |
| `APNEA_DECK_DATA` | `/data` | Database folder |
| `APNEA_DECK_FRAME_ANCESTORS` | empty | Origins allowed to embed the app, separated by spaces |
| `APNEA_DECK_ACCOUNTS` | off | `1` turns accounts on |
| `APNEA_DECK_REGISTRATION` | `approval` | Who can create an account: `open`, `approval` or `closed` |
| `APNEA_DECK_SMTP_HOST` | empty | Mail server for the account e-mails, see [below](#account-e-mails) |
| `APNEA_DECK_OIDC_ISSUER` | empty | Identity provider, see [below](#sign-in-with-oidc) |
| `APNEA_DECK_CLAUDE` | off | `1` lets people connect Claude to their account, see [below](#claude-connector) |

## Accounts

Accounts are off by default. When they are on, each account has its own sessions, cycles, debriefs, templates and saved exercises. An account is a username and a password. An e-mail address is only offered when [account e-mails](#account-e-mails) are set up, and it is optional. Whoever registers enters the password and the address twice, to avoid typing mistakes. People can also add their first and last name, which only they and the administrators can see. Whoever manages the server can still read the database.

1. Back up the `data` folder.
2. Set these two in [`.env`](#settings), or add this to the service in `compose.yaml`, then run `docker compose up -d`:

   ```yaml
       environment:
         APNEA_DECK_ACCOUNTS: "1"
         APNEA_DECK_REGISTRATION: approval
   ```

3. Create the administrator. Nobody can register before this is done:

   ```sh
   docker exec apnea-deck python /app/server.py admin your-name
   ```

4. The command prints an ending such as `/#code=…`. Add it to the address of the app, open it, and choose your password. Everything already stored now belongs to this account.

| `APNEA_DECK_REGISTRATION` | Who can create an account |
|---|---|
| `approval` (default) | Anyone, but the administrator must activate the account before it can be used |
| `open` | Anyone who can reach the address |
| `closed` | Only the administrator, who sends the person a link to choose a password |

- **Public sessions**: sessions are private until their creator makes them public or shares them with accounts they choose. Anyone who can reach the address can then view, run and print them, and see the username, the instructor's name, the text under its goals and the texts of its safety page. Debriefs and session dates are never public. An administrator or a content manager can hide someone else's public session, without changing or deleting it.
- **Shared sessions**: “Share with an instructor”, under “⋯” of a session, invites another account by its exact username, or by its confirmed e-mail address when [account e-mails](#account-e-mails) are set up. There is no list of accounts. The other person accepts or refuses in the app, and receives the session only if they accept. “View” lets them read, run, print and duplicate it; “Edit” also lets them change it, its date and its group. Only the creator can make it public, share it, delete it, put it in a cycle or restore an earlier version. Debriefs, the cycle and the “done” status are never sent. At most 10 people for a session.
- **Two people on a shared session**: someone with “Edit” saves with a network, and compares both versions if the session has changed since they opened it. The creator can still change it offline: if the other person changed it meanwhile, the creator's version becomes a separate private copy, and the app says so. Removing an access takes effect when the other phone next connects. Deleting the session ends the sharing, and a restored session is private.
- **Finding an account**: an invitation says whether an account exists for a username or a confirmed address, so a signed-in person can check an address they already know. Each account has 20 tries a day, and the address is never shown to anyone. An address that is not confirmed and a deactivated account give the same answer as an unknown one.
- **Templates**: session templates, cycle templates and saved exercises are private to each account. An administrator or a content manager can add their own to the shared ones (“Add to shared”), for everyone, including people without an account. What is shared belongs to no account: all of them can change, hide, delete and restore it, and it stays when the person who added it leaves. If two people change it at the same time, the second one is told and nothing is overwritten. “Remove from shared” puts it in “Mine” of the person who removes it. They can also change the provided exercises and session templates in French and English (the language of the app first, the other one on demand, and neither is required), delete them for everyone and restore them. Their changes are kept when the app is updated: if the provided text has changed too, the app shows them both. An exercise of a public session can be copied by anyone with an account. The instructor's name is not included.
- **Use count**: the server keeps, for each exercise and template, a total and the date of the last use. A total below 5 on shared content is shown as “Used less than 5 times”, so that nobody can guess who used it. Administrators and content managers see the exact number and the month of the last use, never who or in which session. Sessions of people without an account stay on their phone and are not counted.
- **Forgotten password**: the administrator creates a link in “Manage accounts”, in the settings, under “Administration”. It works once, for 24 hours. With [account e-mails](#account-e-mails), people can also receive a link themselves. An administrator runs the command of step 3 again for their own account, which also reactivates it if another administrator deactivated it.
- **Removing access**: a device stays signed in for 180 days, renewed as it is used. “Deactivate”, in “Manage accounts”, signs the account out of all its devices. Nothing is erased. Its public sessions are hidden until “Reactivate” restores access; copies made by other people stay.
- **Several administrators**: “Make administrator”, in “Manage accounts”, asks for your password and gives the other person the same rights as yours, including over the accounts. They need to have signed in once, with a password or the identity provider. Administrators can remove each other's rights but never their own, so one always remains. What a person shared with everyone stays shared.
- **Content managers**: “Make content manager”, in “Manage accounts”, lets someone take care of the shared exercises and session templates, the goals by level, the texts of the safety page and the public sessions, without giving access to the accounts: they see no list of accounts, name or address, only the usernames in the log of changes, and cannot name anyone. It asks for a confirmation, not for your password. They can change safety instructions, so choose someone you trust with them. “Remove the content manager role” undoes it.
- **Log of changes**: in the settings, under “Administration”, for administrators and content managers. It keeps each change to the shared exercises and templates, the goals, the text under them and the safety page: who, when, and the text before and after. A filter keeps only the changes to safety instructions. It starts when this version is installed, each line is erased after 12 months, and nobody can change it from the app. Changes to accounts and private sessions are not in it.
- **Limits**: 200 accounts, and 500 items or 20 MB per ordinary account.
- **Turning accounts off again** deletes nothing, but hides everything that belongs to an account until they are turned back on.
- **Going back to a version without accounts** would show everyone's sessions to everyone. Restore the backup instead.

## Account e-mails

Off by default. The app can use an existing SMTP server to tell people that their account was created or activated, to send them a link when they forget their password, and to tell the administrators that an account is waiting. Administrators can also write to the people who agree to it. It needs accounts.

| Variable | Default | Purpose |
|---|---|---|
| `APNEA_DECK_URL` | empty | Public address of the app, used in the links |
| `APNEA_DECK_SMTP_HOST` | empty | SMTP server. Empty: no e-mail |
| `APNEA_DECK_SMTP_PORT` | `587` | Port, often `465` with `tls` |
| `APNEA_DECK_SMTP_SECURITY` | `starttls` | `starttls` or `tls`. The certificate is always verified |
| `APNEA_DECK_SMTP_USER` | empty | Username, if the server asks for one |
| `APNEA_DECK_SMTP_PASSWORD` | empty | Password. Keep it out of any public repository |
| `APNEA_DECK_SMTP_FROM` | empty | Sender address |

1. Set these variables and restart. The app does not start if they are incomplete, and says why.
2. In “My account”, add yours under “E-mail address”, and open the link you receive. You will then be told about accounts waiting for activation.
3. In “Manage accounts”, tap “Send a test e-mail”.

- **Addresses** are optional, used only once confirmed through a link, visible to their owner and the administrators, and deleted on request. They are in the database, so also in its backups.
- **Links**: a forgotten password link works once, for 1 hour. The administrator never receives one: they use the command on the server.
- **Messages**: “Write a message”, in “Manage accounts”, sends a subject and plain text to one, several or all of the active accounts with a confirmed address that ticked “Receive messages from the administrator”. The box is not ticked by default. Each person gets their own e-mail. Replies go to `APNEA_DECK_SMTP_FROM`. No copy is kept, and a restart while sending loses the e-mails that remain. At most 10 messages a day, so check how many e-mails your provider allows.
- **If the mail server is down**, the app keeps working, and the administrator can still copy a password link by hand.
- **Limits**: 5 password e-mails per hour for each account, 5 confirmations per day for each account and each address, and 100 of these e-mails per hour in total.

## Sign in with OIDC

Off by default. People can sign in with an existing OpenID Connect provider, such as Authentik, in addition to the username and password. It needs accounts.

| Variable | Default | Purpose |
|---|---|---|
| `APNEA_DECK_URL` | empty | Public address of the app, in HTTPS. The same as for the e-mails |
| `APNEA_DECK_OIDC_ISSUER` | empty | Issuer address of the provider, in HTTPS. Empty: no OIDC |
| `APNEA_DECK_OIDC_CLIENT_ID` | empty | Client identifier |
| `APNEA_DECK_OIDC_CLIENT_SECRET` | empty | Client secret. Keep it out of any public repository |
| `APNEA_DECK_OIDC_NAME` | `SSO` | Name shown on the button, 40 characters at most |

1. At the provider, create a confidential client. Its redirect address is `APNEA_DECK_URL` followed by `/oidc/callback`, for example `https://apnea.example.org/oidc/callback`. Do not turn on the encryption of the tokens.
2. Set these variables and restart. The app does not start if they are incomplete, and says why.
3. Sign in with your password, open “My account” and tap “Link to…”. The administrator account is still created by the command on the server.

- **Existing accounts** are linked by hand, with their password. They are never matched by name.
- **New people** choose a nickname, then follow `APNEA_DECK_REGISTRATION` like everyone else. With `closed`, only accounts that are already linked can sign in this way.
- **What is kept**: the address of the provider and its technical identifier for the person. The app does not ask for the e-mail address or the name.
- **Accounts without a password**: an account created this way has none. The administrator can send a password link, which is needed before unlinking the account, adding an e-mail address, or changing provider.
- **Changing provider**, or how it identifies people (the “subject mode” in Authentik), breaks the links. Everyone signs in with their password and links their account again.
- **If the provider is down**, the app keeps working, and so do passwords and devices already signed in.
- **Blocking someone at the provider** does not sign them out of the app: deactivate their account too. Signing out of the app does not sign out of the provider.
- **If signing in fails**, `docker logs apnea-deck` gives the reason.

## Claude connector

Off by default. Each person can let [Claude](https://claude.com), Anthropic's AI assistant, read the content of their own account and propose sessions. The app becomes a custom connector for Claude (a remote MCP server). It needs accounts, and a public address in HTTPS. Without them it stays off, and `docker logs apnea-deck` says why. The rest of the app needs no external service.

| Variable | Default | Purpose |
|---|---|---|
| `APNEA_DECK_CLAUDE` | off | `1` turns the connector on |
| `APNEA_DECK_URL` | empty | Public address of the app, in HTTPS and without a path. The same as for the e-mails |

1. Set these variables and restart.
2. Claude connects from Anthropic's servers, not from the phone. If a firewall or a filter stands in front of the app, let in the [addresses published by Anthropic](https://platform.claude.com/docs/en/api/ip-addresses). All the customers of Anthropic share them, so they do not replace the sign-in.
3. If a reverse proxy asks for its own sign-in, leave out `/mcp`, `/.well-known/oauth-protected-resource`, `/.well-known/oauth-authorization-server`, `/oauth/register` and `/oauth/token`.
4. Each person then adds a custom connector in Claude, under “Customize”, “Connectors”, with `APNEA_DECK_URL` followed by `/mcp`, for example `https://apnea.example.org/mcp`. Claude opens the app: they sign in as usual, then tap “Allow”. There is no key to copy.

| | Without the debrief box | With the box |
|---|---|---|
| Read one's own sessions and cycles, without the name of the instructor | Yes | Yes |
| Read one's own, provided and shared exercises and templates, and the goals of the levels | Yes | Yes |
| Read one's own debriefs: steps, durations and remarks, never the incidents | No | Yes |
| Propose a session or a new cycle, correct a proposal not reviewed yet | Yes | Yes |
| Change, delete or publish a session, change shared content or safety texts, see the accounts | No | No |

- **Privacy**: what Claude reads leaves the server and goes to Anthropic. Student names and health information must not be written in the app, nor in the conversation with Claude.
- **Review**: what Claude prepares arrives under “To review”, apart from the sessions. The server checks the format, not whether a session is safe: the instructor has to read it all and adapt it to the group. The introduction and its safety instructions are always added by the app.
- **Administrators and content managers** have the same limits: Claude never gets their extra rights.
- **End of the access**: “Turn off the access”, in “My account”. It also ends after 90 days without use, when the password changes or is reset, and when the account is deactivated. An account has one access at a time: connecting Claude again replaces it.
- **Turning the connector off** ends every access. Proposals already received can still be reviewed.
- **Limits**: 50 proposals waiting and 100 writes a day for each account. Proposals count in its storage.


## Development

```sh
APNEA_DECK_DATA=./data python3 app/server.py
python3 -m unittest discover tests
python3 tests/browser.py   # needs Playwright
```

`app/provided.json` repeats the exercises, templates and goals of the page, for the Claude connector. After changing them in the page, run `python3 tests/provided.py`. The browser tests check that it is up to date.

Pushing a tag such as `v1.0.0` publishes the image to `ghcr.io`, then updates the [demo](#demo) on GitHub Pages.

Each merge that changes the page also updates a [preview](https://davidszerman.github.io/apnea-deck/preview/) of the next version, next to the demo. It may contain errors: do not use it for a real session. Its data is separate from that of the demo.

The demo is the page of the app, prepared by `demo/build.py`. To try it on your computer:

```sh
python3 demo/build.py /tmp/demo/apnea-deck
python3 demo/build.py /tmp/demo/apnea-deck/preview --preview   # the preview, in /apnea-deck/preview/
python3 -m http.server 8001 --directory /tmp/demo   # then open http://localhost:8001/apnea-deck/
```

To publish the demo of a fork, set the source to “GitHub Actions” in Settings, Pages. Forks with another name must also change the default paths in `demo/build.py`.

## Developed with Claude

This project is developed with [Claude](https://claude.com), Anthropic's AI assistant. [@davidszerman](https://github.com/davidszerman), a freediving instructor, defines the needs, reviews the changes, and decides what gets merged. Claude writes most of the code, the tests and the documentation.

## Contributing

Bug reports and suggestions are welcome in the issues, in English or French.

## License

[MIT](LICENSE)
