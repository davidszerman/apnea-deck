# Changelog

What changed in each version. Every pull request adds its changes under “Unreleased”.

## Unreleased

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
