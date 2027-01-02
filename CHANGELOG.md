# Changelog

What changed in each version. Every pull request adds its changes under “Unreleased”.

## Unreleased

## 1.7.3

Nothing changes in the database: going back to 1.7.2 needs no restore. Reload the page on each phone.

### Added

- The README is also in French, in `README.fr.md`, with a link between the two languages at the top of each file. A test checks that both keep the same sections, settings, commands and images. (#119)
- On the page of a session, tap an exercise to unfold its instructions, its safety instructions and its timer, without opening “Edit”. Several can be open at once. (#122)

### Changed

- “Safety page” is always visible on the page of a session, between the goals and the schedule. It is no longer behind “⋯”. (#121)
- On the home page, when nobody is signed in, the account block is at the top, above the sessions. It was between the sessions and the cycles, or at the very bottom. (#125)
- “Create an account” asks for the password and the e-mail address twice, and says which one differs before sending anything. The address stays optional. The nickname rules only appear when the username is not valid, and the text under the address is shorter. (#127)

## 1.7.2

**Before updating: back up the `data` folder.** The database gets one more column and nine more tables at startup, and what the administrators share leaves their account. Going back to an earlier version hides it, and the backup brings it back. Sessions shared with other accounts would be private to their creator again. Reload the page on each phone.

### Added

- Content managers: an administrator can let someone take care of the shared exercises and session templates, the goals by level, the texts of the safety page and the public sessions, without any access to the accounts. (#100)
- The exercises and templates added to the shared ones can be changed, hidden, deleted and restored by every administrator and content manager, with their earlier versions. If two people change the same one, the second one is told and nothing is overwritten. (#100)
- Safety instructions that change in the default safety page, or in an exercise or template added to the shared ones, are compared and confirmed before saving, like those of the provided exercises. (#100)
- Use count: each exercise and session template says how many times it was picked, and the list can be sorted by it. The count starts when this version is installed, and a deleted session still counts. With accounts, shared content used less than 5 times shows no exact number, except to administrators and content managers. (#111)
- Favourite exercises, with a star at the end of each row, and the last five picked, at the top of the library and when choosing an exercise. They follow the account, and are part of the export. (#107)
- Optional connector for Claude, off by default (`APNEA_DECK_CLAUDE`): each person can let Claude read their own sessions, cycles and exercises, and the debriefs if they tick the box, never the incidents. What Claude prepares arrives under “To review” and cannot be started, printed or shared before “I have reviewed this session”. The app always adds the introduction and its safety instructions. “My account” turns off the access. (#103)
- “Install the app” in the settings, with the steps to follow on an iPhone and a warning that the installed app starts empty there. The home screen icon is now right on iPhone and Android. (#112)
- “Text size” in the settings: normal, large or very large, on each phone. The live session and the printed sheet do not change. (#109)
- Cycle templates in the library, with two provided cycles of six sessions, “Relaxation and static” and “Technique and dynamic”. “Create this cycle” makes ordinary sessions, private and without dates. A cycle can be saved as a template, without dates, group, instructor or debriefs, and administrators and content managers can share it. (#106)
- “Suggest a session”: a first version put together from the saved exercises, for a time slot and a theme, offline and without AI. It never goes over the time slot and never uses an exam test. Saved exercises get an optional theme. (#105)
- Student display: during a session, the exercise, its safety instructions and the timer in very large type, on the same device or on a tablet that scans a QR code, without an account. It controls nothing and makes no sound. The timer disappears after 6 seconds without news from the phone, or when “Incident” is open, and two new safety messages send the students back to the instructor. (#104)
- Share a private session with chosen accounts, to view or to edit, by exact username or confirmed e-mail address. The other person accepts or refuses, runs it on their own phone, even offline, and keeps their own debrief. Nothing is overwritten when two people change it. The privacy text of the home page and the one under the e-mail address say so. (#108)
- Log of changes to the shared content, for administrators and content managers: who, when, the text before and after, and a filter on safety instructions. It is kept for 12 months and starts when this version is installed. (#110)

### Changed

- What is shared with everyone belongs to no account: it stays when the person who added it loses their role or is deactivated. What a former or deactivated administrator had shared was no longer visible: it stays private in their account. (#100)
- Changes to an exercise or template added to the shared ones are sent with “Save”, and a network is needed. (#100)

## 1.7.1

**Before updating: back up the `data` folder.** The database gets one more table at startup. Nothing already saved changes. Reload the page on each phone.

### Added

- “+ New session template” in the library, like “+ New saved exercise”. It starts with the introduction and its safety instructions.
- The administrator can change the provided session templates for everyone, delete them and restore them, like the exercises. Safety instructions that change are compared and confirmed before saving. (#98)

### Changed

- “Manage accounts” is now in the settings, under “Administration”, with the other pages of the administrator, instead of “My account”.
- “My account” shows the first name, last name and e-mail address directly, and they are changed there. A new address still needs the password and a link to confirm it.
- Administrator's forms in French and English show the language of the app first, and the other one on demand (“Other language to change”). A text changed in one language only is pointed out.
- Neither French nor English is required any more in the provided exercises: an empty field takes the text of the other language. (#98)
- “Offer to everyone” is now “Add to shared”, and it is at the top of a saved exercise or template. What the administrator adds moves from “Mine” to “Shared”, where they can still change it, and the app confirms it.

## 1.7.0

**Before updating: back up the `data` folder.** The database gets one more table and three more columns at startup. Nothing already saved changes. Reload the page on each phone.

### Added

- With accounts, the administrator can change the provided exercises for everyone, exam tests included, in a single form for French and English. A changed or removed safety instruction is shown, old and new, and has to be confirmed. For an exam test, the app asks to check its source. (#69)
- The administrator's changes are kept after an update. If the provided text has changed too, the app shows both and lets them choose. “Return to the provided text” undoes a change. (#69)
- The administrator can delete a provided exercise for everyone, except “Introduction”, and restore it from “Deleted exercises”. (#69)
- “Copy to my saved exercises” on each exercise of one's own sessions, and of public ones with an account. The administrator can also copy it to the shared exercises. Sessions are not changed. (#69)
- The back button of the phone goes back to the previous page instead of leaving the app. During a session it never leaves the timer, and the incident instructions stay. (#70)
- Three tabs at the bottom of the screen: sessions, library and settings. Each phone can choose a beginner mode instead, under “Layout”, without an account and without a network. Tabs are hidden during a session. (#72)
- A search field in the exercise library. (#72)
- On a window at least 1,000 pixels wide, the menu is on the left, and the list of sessions stays beside the open one. The library works the same way, and the edit page has two columns. The timer screen does not change. (#80)
- People can add their first and last name in “My account”. Only they and the administrators can see them. (#73)
- “Manage accounts” shows the names and the creation date of each account, with a search and a filter by state. (#73)
- The administrator can write to one, several or all of the people who agreed to it. The box is not ticked for existing accounts. Each person gets their own e-mail, and no copy is kept. (#73)
- An administrator can name other administrators, with their password, and remove their rights, but never their own. (#73)
- A preview of the next version, next to the public demo: it shows what is merged but not published yet, and says so. Its data and its offline copy are separate. The public demo still follows the published versions. (#75)
- A message with a “Reload” button when the server has a new version, never during a session, a debrief or a form. The version is at the bottom of the settings. (#81)
- “Share”, behind “⋯” of a session: a QR code and a link that open the public session, without an account. A private session has to be made public first. (#82)
- “Add to the calendar” for a session with a date or a whole cycle: a filled-in event in Google Calendar, or a file for another calendar. It holds the programme and the link to the session, never the remarks nor the debrief. (#83)
- From 5 minutes late, the top bar of a session opens up to three ways to catch up, which can be undone. (#84)
- In a cycle, the next session of the same type offers the exercises that were skipped, changed or replaced, as first planned. (#85)
- “Season summary”, from September to August, with all the past seasons. (#86)
- “Create a table” in a static exercise: a recovery that gets shorter, in time or in breaths. Four safety instructions are added, and can be changed or removed. Below 30 seconds or 6 breaths, a warning has to be confirmed. The two lines always printed on the safety page stay. (#87)

### Changed

- The public sessions of a deactivated account are hidden until it is reactivated, and what a person offered to everyone is no longer offered while they are not an active administrator. (#73)
- “Programme” no longer suggests skipping the warm-up to catch up a delay. (#84)
- The text about the e-mail address now mentions the messages of the administrator. (#73)
- The server command that gives an administrator a new password also reactivates their account. (#73)
- Shorter home page: the next session is in a frame, done sessions and debriefs are folded, and the settings and the administrator's pages have their own page. The title band is smaller and keeps the swimmer, on each of the three tabs. “Help” is in this band, at the same place everywhere. (#72)
- Tapping a session opens it. “Edit” is on its page with “Duplicate”, and both leave the list, which no longer shows the cycle nor the total of the exercises: they are on the page of the session. (#72)
- “Paste a text” is on the “New session” page, and public sessions are in the library. (#72)
- Page of a session: “Start the session” is always in sight at the bottom of the screen, each exercise takes one or two lines, and the warning about the start time is above the schedule. The date, the times and the type of session are under the title. (#78)
- “Duplicate”, “Save as template”, “Copy the text”, “Safety page” and “Delete the session” are behind “⋯” on that page. (#78)
- Shorter edit page: title, date, times and type of session, then the exercises. The other settings are in two folded lines, “Group and organisation” and “Sounds and announcements”, which show their values. Tap the name of an exercise to open it: “Remove” and “Copy to my saved exercises” are on its page. The actions of the session page are no longer repeated there. (#79)
- “Run this session” is now “View the session” on the edit page, because it starts nothing. (#79)
- The swimmer has the same size on the three tabs.
- The folded list of done sessions on the home page is now called “Séances réalisées”, “Completed sessions” in English.

### Fixed

- A change made just before going back to the home page could be replaced by its older version, when a slow answer from the server arrived after the change was sent. (#91)

### Documentation

- The README explains how to copy the database without losing the latest changes.
- The README shows screenshots of the home page, a session, the poolside timers and the printed sheet, with the fictitious sessions of the demo.

## 1.6.6

### Added

- The pool tests of AIDA, PADI, CMAS and Molchanovs are among the provided exercises: static, dynamic and no fins, one exercise per test. Each one recalls that the official document in force prevails. They appear in existing installations without an import, and saved data does not change. (#65)

### Changed

- In the exercise library, the exam tests, including those of the FFESSM, are under one folded line per federation at the end of “Shared”: “Épreuves AIDA (6)”, “AIDA tests (6)”. (#65)
- The display is “Automatic” by default: light or dark, like the phone. A phone where “Light” or “Dark” was chosen keeps it. The demo also goes back to “Automatic” when it is reset.

## 1.6.5

**Before updating: back up the `data` folder.** The durations already saved are converted, as explained under “Changed”. An earlier version does not know the separate setup time and shows shorter sessions.

### Added

- “Edit this text” under the goals of the levels, in each session and personal template. The text can be changed or emptied, 200 characters at most. It follows copies, templates and public sessions, and is used on screen and on the printed sheet (print, PDF and Word). (#55)
- With accounts, the administrator sets the default text in “Goals by level”, in French and English. Sessions where it was not changed follow it. (#55)
- “Beeps before the end of the timer” in each session: 3 seconds as before, or one more beep at 5 or 10 seconds, then 3, 2, 1. Templates, copies, public sessions and exports keep it. (#51)
- In a step without a timer, the time left is as large as a timer, above the instructions, in seconds during the last minute. After the planned time, it shows the time exceeded, on yellow. It never beeps. (#51)
- A session opened from the home page or from a cycle can be saved as a template or duplicated without going through “Edit”. These buttons are at the top, with “Print, PDF or Word”, which was below the exercises.
- “Incident” is now kept for the debrief: its time and the exercise in progress, at the top, with “Remove” in case of a mistake. It is also in the copied text and in the export, and never in a public session. “Finish without a debrief” and “Discard” warn that it will be lost. The incident screen does not change. An earlier version ignores this line. (#53)
- The page of a session shows its cycle, its place in it and the goal of the cycle. Tapping the line opens the cycle. The name and the place are also on the printed sheet, the PDF and the Word file, unless “Show the cycle” is unchecked. The cycle of a public session stays private. (#57)
- The pool tests of the FFESSM exams (AEL, AP, ACEL, AC, IE) are among the provided exercises, one exercise per test: “Examen AP : statique 2:00”, “AP exam: static 2:00”. The 400 m and the mannequin have a timer that counts up. They appear in existing installations without an import, and saved data does not change. (#61)

### Changed

- Safety: “Never hyperventilate, never without supervision.” under the goals is no longer fixed, since it is part of this text. A reminder says so when editing it. The safety page of the printed sheet always keeps “Never hyperventilate, never hold your breath without supervision.” and the alert line. The provided text does not change. (#55)
- During a session, the timer is blue for a breath-hold and green for a recovery, with the word in larger type. A yellow frame marks the last 10 seconds, instead of a yellow background that hid the difference. The colour stays neutral when the timer counts down to the next start, because someone may still be swimming. No safety message changes. (#51)
- The setup time counts in every exercise, with or without a timer, and so in the total, the times, the printed sheet and the early or late indicator. The duration you enter is the exercise alone, and the app adds the setup: “12 min (exercise 10, setup 2)”. The types “Other” and “Recovery” have none. Each exercise can have its own value. In texts: `## Name | 10 | mise en place 5` or `## Name | 10 | setup 5`. (#49)
- Sessions not done yet, personal templates and saved exercises are converted once. If the duration already covered the estimate and its setup, the setup is taken out of it (22 minutes become 20 + 2). Otherwise it is added (10 minutes become 10 + 2), so some sessions become longer. Sessions already done, debriefs and a session in progress do not change. The server receives a converted item the next time it is edited. (#49)
- The provided templates are adjusted in the same way, and still fit their 90 minutes. (#49)
- The line that compares the time slot with the exercises is in a frame: yellow when less than 10 minutes are left, red when the exercises are longer than the session.
- Choosing a “Time to get ready” changes the duration of the exercise, rounded up to the minute, and so the total of the session. The duration can still be edited. The estimated duration shows this time separately. Exercises already saved do not change until this time is chosen again.

### Fixed

- A public session with a level disappeared from the home page when the app was opened again. (#55)
- The “Light” display stays light on an Android phone in dark mode: the browser no longer darkens the page by itself.

## 1.6.4

### Added

- In dynamic, a sentence says that the beep is only for the first diver, and when the others start. It is shown in the exercise form and under the timer. The safety reminders do not change. (#43)
- “Time to get ready before the first start” in each exercise, for every timer except the countdown: none by default, 10 minutes at most. “Start without waiting” skips it. In texts: `préparation 0:30` or `ready 0:30` at the end of the timer line. (#43)
- An English demo for GitHub Pages, without a server: each visitor has their own, in their browser, and it starts afresh every day at 1 am, Paris time. `demo/build.py` prepares it from the page of the app, and a workflow publishes it after each release. Installed apps do not change. (#46)

### Changed

- In dynamic, the voice says “First diver, set 3” instead of “Start 3”. (#43)

### Before updating

- Back up the `data` folder. Existing sessions do not change. An earlier version ignores the time to get ready.

## 1.6.3

### Added

- “Safety page” in each session and personal template: change the safety requirements, the advice and the notes of the printed sheet (print, PDF and Word). It also opens from the print page. An emptied safety field gets the default text back. (#41)
- With accounts, the administrator sets the default texts in French and English, and can return to the provided ones. Sessions follow them, old ones included, except for the fields changed in the session. (#41)
- A safety text is always printed on this page and cannot be edited: “Never hyperventilate, never hold your breath without supervision.” The alert line cannot be edited either. The other provided texts do not change. (#41)
- A message when the safety page is longer than one page. (#41)

### Changed

- When editing an exercise, instructions and safety instructions are typed in two separate fields. Typing `!` is no longer needed; if it is typed, the line still counts as a safety one. After a change, the safety lines come after the other ones; an exercise whose instructions are not changed keeps its order. (#39)
- Pasted and copied texts still use `!` before a safety instruction. (#39)

### Before updating

- Back up the `data` folder. A table is added for the default texts, and existing sessions do not change. An earlier version ignores the new texts.

## 1.6.2

### Added

- “Download as PDF”: a landscape A4 file made by the app, even offline, without the print window. If a text contains characters that the PDF cannot show, such as emoji, a message says so and no file is made. (#37)
- Instructor's name and page number at the bottom of each page of the sheet, in print, PDF and Word. When printing more than two pages, the page numbers need a recent browser. (#37)

### Changed

- The PDF and Word files are named with the date and the title, for example `2027-01-05-Seance-statique`. The type of session replaces an empty title. (#37)
- “Print or save as PDF” becomes “Print”. A web page cannot choose the orientation of the print window, so a text recalls to choose landscape. (#37)
- The sheet only shows the goals of the session type: static, or distance and series. Depth stays visible in the app. The safety text under the goals does not change. (#37)
- “Goal of the day” is hidden on the sheet when it is empty or only gives the type of session. (#37)
- The notes fill the rest of the safety page. (#37)

### Before updating

- Back up the `data` folder. Stored data does not change.

## 1.6.1

### Added

- `.env.example`: every setting with example values, to copy to `.env`. `compose.yaml` can read it with `env_file`, and the README explains how. Existing installations have nothing to change.
- Goals by level: tick the levels supervised in a session (AEL, AP, ACEL, AC, IE) to recall their goals when preparing and starting it, in public sessions and templates, and on the printed sheet. During the session they are behind a “Goals” button, under the timer. The values come from the FFESSM manuals. (#25)
- A safety text is always shown with the goals and cannot be edited: “End-of-course goals, not today's programme. Never hyperventilate, never without supervision.” (#25)
- With accounts, the administrator changes the goals for everyone, adds and hides levels, and can return to the FFESSM values. (#25)
- Dark, high-contrast display, set on each phone: light by default, dark, or automatic. The incident screen and the printed sheet do not change. (#30)
- Voice announcements, off by default and set for each session: starts and recoveries, time left at two adjustable moments, last set. They come on top of the beeps, use only voices installed on the phone, and stay silent during a static breath-hold unless asked. When the start waits for the instructor or for the OK sign, the voice never says to go. (#31)
- A safety text under the voice settings: “The voice helps follow the timer. It does not replace supervision.” (#31)
- Training cycles: sessions in order towards a goal, with optional levels, progress and the next session. A cycle is private and can be duplicated with its sessions. (#32)
- “Earlier versions” of a session, template, saved exercise, debrief or cycle, and “Recently deleted” on the home page. The version that is replaced is kept too, and a restored session is private. (#28)
- “My data” exports everything to one file and imports it. Nothing is overwritten: what differs arrives as a copy. The file contains no username, password or e-mail address. (#29)

### Changed

- The timer keeps running, with its beeps, while “Programme” is open. It stays visible at the top, next to “Incident”. (#27)
- If the page reloads during a session, the timer comes back paused where it was, with a new warning: “Timer interrupted, now paused. Check where the group is before starting it again.” Before, it started again from the beginning. (#27)
- Printed sheet and Word file: the exercises stay on one page whenever the text can be 9 points or more. The size is now measured instead of estimated, so the text is as large as possible. When level goals take too much room, they move to the safety page with their safety text. (#33)
- If the exercises still do not fit, a message says so before printing. The table continues on another page with its column titles, no exercise is cut in two, and no instruction is removed. (#33)

### Before updating

- Back up the `data` folder. The database is not converted.
- Without accounts, anyone who has the address can now also see and restore deleted items. (#28)
- Going back to an earlier version hides the cycles, without deleting them, but a phone that has some then keeps showing “Not sent yet” and may not send deletions until the server is updated again. (#32)

## 1.6.0

### Added

- Optional account e-mails through an existing SMTP server, off by default: account created, account activated, forgotten password, and a notice to the administrator when an account is waiting. A test button is in “Manage accounts”. (#13)
- Optional e-mail address for each account, confirmed through a link, visible to its owner and the administrator only, and never kept on the phone. (#13)
- Optional sign-in with an OpenID Connect provider such as Authentik, off by default, in addition to the password. People choose a nickname the first time, and an existing account is linked by hand from “My account”. Only the provider's address and a technical identifier are kept. (#6)
- `APNEA_DECK_OIDC_*` settings. The app does not start if they are incomplete, but it starts when the provider is down. (#6)
- The administrator can deactivate an account and reactivate it later, with or without OIDC. Nothing is erased, its devices are signed out, and its public sessions stay visible. (#6)
- `APNEA_DECK_URL` and `APNEA_DECK_SMTP_*` settings. The app does not start if they are incomplete. (#13)
- “Distances (dynamic)” timer: one distance for each breath-hold, with starts at a fixed interval or after a number of breaths. (#18)
- Recoveries can be a number of breaths instead of a time, except with alternating buddies. The next breath-hold then starts only when the instructor taps “Start”. (#18)
- Two safety reminders: start only after the previous diver's OK sign, with distances, and never hyperventilate, wherever breaths are counted. (#18)
- Estimated duration of exercises with the “Distances” timer, from the first start to the last arrival, in the exercise form and the session page. It uses the number of participants, the number of lanes and the average time for 25 m, set for each session. It never replaces the planned duration by itself and is never shown while the timer runs. (#22)
- Estimated duration of “Breath-holds and recoveries” and “Static, alternating buddies”: the sum of the breath-holds and the recoveries, with 5 seconds per counted breath. The number of participants does not matter. (#22)
- Every estimate includes a setup time, to set up and explain the exercise. It is set for each session, 2 minutes by default, and shown apart from the exercise itself. (#22)
- For each exercise with distances, the next diver starts after the previous diver's OK sign, as before, or with a gap in seconds. With a gap, the timer shows a new safety reminder: “Safety by the previous diver, 30 s between divers.” The OK sign reminder does not change for all other exercises. (#22)

### Changed

- The provided exercise “8 x 25 m, counted breaths” now has a “Distances” timer, with a gap of 10 seconds. Its instructions do not change. (#22)
- “Breath-holds and recoveries” has one field for each breath-hold and each recovery, in order, with − and + buttons in steps of 5 seconds. Two boxes give the same duration or the same recovery to all of them. Same for “Static, alternating buddies”, with one recovery per set. The stored format does not change. (#17)
- “Récupération” replaces “repos” in French, and “recovery” replaces “rest” in English. Sessions pasted with the old words are still understood. (#17)
- The privacy texts in the help mention the e-mail address. (#13)

### Before updating

- Back up the `data` folder: two tables and a column are added to the database at the first start.
- Going back to an earlier version shows deactivated accounts as waiting for activation. Do not tap “Refuse” there: it would delete the account.
- An older version of the app cannot open a session that uses the new timers. Reload the page on every phone before using them. With an exercise that has a gap between divers, it shows the OK sign reminder instead of the new one. (#18, #22)

## 1.5.1

### Fixed

- Changes made before the home page has finished loading are now sent without going back to it. What is being edited is never replaced. (#12)
- The word “false” no longer appears next to “Start the session” when the start time is less than two hours away.

## 1.5.0

### Added

- Optional date on each session. The home page sorts sessions into upcoming, date passed to confirm, no date, and done. Without any date, it stays as before. (#8)
- A finished session is marked as done, with or without a debrief, unless its date is still to come. This can be corrected by hand. (#8)
- The date is used for printing, and in the text that is copied or pasted. It is never shown to other people when a session is public. (#8)

## 1.4.0

### Added

- Session templates. Two are provided with the app, any session can be saved as a personal template, and using one always creates a separate session. (#5)
- Shared templates, when accounts are on: the administrator can offer their session templates and saved exercises to everyone, and hide the provided ones. They are available without an account, and offline after a first visit. (#5)
- Each saved exercise says whether it is intended for static, dynamic or both. Existing ones are sorted from their type. (#5)

### Changed

- The 16 provided exercises and 2 provided sessions are no longer copied into each account, so everyone gets their improvements. Copies that were never edited are hidden from the lists, but not deleted. (#5)
- Choosing an exercise shows all of them. Buttons narrow the list to static or dynamic. Before, exercises of the other discipline were hidden. (#5)
- “New session” offers an empty session or a template. An empty session still starts with the introduction and its safety instructions. (#5)

### Before updating

- Back up the `data` folder: a table is added to the database at the first start.

## 1.3.0

### Added

- Public sessions, when accounts are on. The creator makes a session public or private. Everyone can view, run and print it, only its creator can edit it, and other accounts can duplicate it into a private copy. Debriefs and saved exercises are never public. (#4)
- The administrator can hide someone else's public session, and show it again. Its creator keeps it and is told. (#4)

### Changed

- `APNEA_DECK_REGISTRATION` is now `approval` by default instead of `open`: the administrator activates each new account. Set it to `open` to keep free registration. (#4)
- The privacy texts mention public sessions. (#4)

### Before updating

- Back up the `data` folder: two columns are added to the database at the first start.

## 1.2.0

### Added

- Optional accounts with a username and password, off by default. Each account has its own sessions, debriefs and saved exercises. (#3)
- `APNEA_DECK_ACCOUNTS` and `APNEA_DECK_REGISTRATION` settings: registration can be open, approved by the administrator, or closed. (#3)
- `server.py admin NAME` command to create the administrator or reset their password. (#3)

### Changed

- The privacy texts on the home page and in the help depend on whether accounts are used. (#3)
- When accounts are on, the app tells people without one that their sessions stay on the phone, and that an account saves them online. (#3)

### Before updating

- Back up the `data` folder: the database is converted at the first start, even with accounts off. Do not go back to an older version once accounts have been used, because it would show everyone's sessions to everyone.

## 1.1.0

- English interface. (#2)

## 1.0.0

- First version: the app, its server, tests and Docker image. (#1)
