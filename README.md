# Apnea Deck

A poolside companion for freediving instructors: plan a pool session, run it from your phone at the edge of the pool, and keep a record of what was actually done.

> Available in English and French. The language follows the browser and can be changed on the home page.

## Features

- **Session planning**: static or dynamic session, start and end times, automatic timing of each phase, instructor name.
- **Poolside mode**: large display, current phase, and how far ahead or behind schedule you are. Any step can be skipped.
- **Timers**: fixed departures, sets with recovery, alternating buddy pairs, free timer, and breaks.
- **Exercise library**: save your usual exercises and reuse them in any session.
- **Optional debrief**: note what was done, skipped, changed or replaced.
- **Print and export**: PDF or Word, to bring a paper copy to the pool.
- **Duplicate** an existing session to prepare the next one.
- **Works offline**: sessions are stored on the phone and synchronised with your server when the network is back.

## Safety

Apnea Deck is an organisation tool. It does not monitor divers and does not replace a qualified instructor, direct supervision or a rescue plan.

- Never practise breath-holding in water without direct supervision.
- Never hyperventilate before a breath-hold.
- The instructor remains responsible for adapting every session to the group.

## How it works

- A single web page, installable on the phone's home screen.
- A small server written in Python using only the standard library, with a SQLite database.
- Self-hosted with Docker. No third-party service, no tracking.

**There is no login.** Anyone who can reach the address can read and edit the sessions. If that is not what you want, put the app behind an authenticating reverse proxy.

When the same session is edited on two devices, the last version sent wins. The server keeps the 20 previous versions.

## Installation

You need Docker with the Compose plugin. These instructions work once the first version has been released.

1. Create a folder with its data directory, owned by the user the app runs as:

   ```sh
   mkdir -p apnea-deck/data && cd apnea-deck
   sudo chown 1000:1000 data
   ```

2. Download [`compose.yaml`](compose.yaml) into this folder.
3. Start it with `docker compose up -d`, then open <http://localhost:8000>.

To use it on a phone, publish it behind a reverse proxy with HTTPS: browsers only allow offline use over HTTPS. Then add the page to the home screen.

Everything is stored in `data/apnea-deck.db`. Include this folder in your backups.

| Variable | Default | Purpose |
|---|---|---|
| `APNEA_DECK_PORT` | `8000` | Port inside the container |
| `APNEA_DECK_DATA` | `/data` | Database folder |
| `APNEA_DECK_FRAME_ANCESTORS` | empty | Origins allowed to embed the app, separated by spaces |

## Development

```sh
APNEA_DECK_DATA=./data python3 app/server.py
python3 -m unittest discover tests
python3 tests/browser.py   # needs Playwright
```

Pushing a tag such as `v1.0.0` publishes the image to `ghcr.io`.

## Developed with Claude

This project is developed with [Claude](https://claude.com), Anthropic's AI assistant. [@davidszerman](https://github.com/davidszerman), a freediving instructor, defines the needs, reviews the changes, and decides what gets merged. Claude writes most of the code, the tests and the documentation.

## Contributing

Bug reports and suggestions are welcome in the issues, in English or French.

## License

[MIT](LICENSE)
