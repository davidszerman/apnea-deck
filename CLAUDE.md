# Working on Apnea Deck

- Never push to `main` and never merge: open a pull request, David merges.
- New code, comments and documentation are in English.
- The interface is bilingual. Texts are written in French in the code and wrapped in `_()`; add the English one to `EN` in `index.html`. Stored data keeps its internal French keys, whatever the language.
- The README exists in English (`README.md`) and in French (`README.fr.md`): change both together.
- No runtime dependency: Python standard library, SQLite, and a single HTML page.
- Before opening a pull request, run `python3 -m unittest discover tests` and `python3 tests/browser.py`.
- Phones may keep old data in `localStorage` (`bassin-2`): any format change must still read it.
- Never weaken safety messages, and never commit session data, participant names or health information.
