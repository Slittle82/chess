# Little-Chess

**Little-Chess** is a completely self-contained Swiss-system chess
tournament manager with **zero third-party dependencies**.

It comes in two forms — pick whichever suits you:

| | Local app (`/` + `tournament/`) | Browser app (`/docs`) |
|---|---|---|
| Runs | Python on your PC (`run.bat`) | Any browser / GitHub Pages |
| Backend | Local web server + **SQLite** | None — pure client-side JS |
| Data stored in | `tournament.db` file | the browser (localStorage) |
| Internet needed | Never | Only to *load* the page if hosted; runs offline after |
| Best for | A scoring PC at the event | Zero-install access, sharing a link |

Both share the same Swiss pairing rules, tie-breaks, and export formats.
The local app is the canonical, file-backed version; the browser app is a
faithful client-only port (the Swiss engine is reimplemented in JavaScript
and verified against the Python engine).

### Run the browser version online (GitHub Pages)

This repo's `/docs` folder is a complete static site. To publish it:

1. Push this repo to GitHub.
2. In the repo: **Settings → Pages → Build and deployment**, set
   **Source = Deploy from a branch**, **Branch = `main`**, **Folder = `/docs`**, Save.
3. After a minute it is live at `https://<your-username>.github.io/<repo-name>/`.

You can also just open `docs/index.html` directly in a browser — it works
with no server at all.

---

## Local app (Python)

The local app runs as a web application on `localhost` and opens in your
browser automatically. All data is stored in a single SQLite file
(`tournament.db`) next to the application and is saved after every action.

---

## Requirements

- Windows PC (also works on macOS/Linux)
- Python 3.10 or newer — that's it. No `pip install`, no internet.

### Installing Python (one-time, can be done from offline media)

1. Get the Python installer from [python.org/downloads](https://www.python.org/downloads/)
   (or copy it from a USB stick — the installer itself works offline).
2. Run it and **tick "Add python.exe to PATH"**.

## Starting the application

**Double-click `run.bat`** — or from a terminal:

```
python app.py
```

The app starts at `http://127.0.0.1:8625/` and opens your browser. The
server binds to 127.0.0.1 only; nothing is ever accessible from the
network. Press `Ctrl+C` (or close the window) to stop — your data is
already saved.

Options: `python app.py --port 9000` (different port), `--no-browser`.

---

## Using the app

### 1. Setup
Enter a tournament name, number of rounds (1–20), and the competitors —
one name per line (2–500 players, duplicates rejected). Or click
**Load sample tournament** to explore with pre-played demo data.

Once the tournament exists, the Setup page lists every player with
these actions — all available at any time, including mid-tournament:

- **Edit** — fix a misspelt name or team. History, standings and exports
  pick up the correction immediately.
- **Add a player** — late entries are paired from the next round
  generated. By default they receive a **½-point bye for every round
  already paired** (untick the box to start them on 0). These half-point
  byes appear in History and the pairings exports, count in the Byes
  column, and do not stop the player later receiving the normal 1-point
  pairing bye.
- **Pause / Resume** — a paused player sits out (no game, no points) until
  resumed. Useful for someone missing a round or two.
- **Withdraw / Reinstate** — marks a player as having left the
  tournament; they are never paired again unless reinstated.
- **Remove** — only for a player who has never been paired (e.g. added by
  mistake); any ½-point byes they were given are removed too.

Paused and withdrawn players stay in the standings (with a badge), and
their games still count towards their opponents' tie-breaks. Status
changes apply when the next round is generated; if the player already has
a game in the current round, enter its result as usual. The Pairings page
lists anyone not paired that round.

### 2. Pairings
Generate round 1 (random shuffle, random colours, random boards). Later
rounds are paired by the Swiss engine:

- players grouped by score, highest groups paired together
- nobody ever plays the same opponent twice
- colours balanced; three identical colours in a row avoided
- odd score-groups float a player to the adjacent group
- board 1 always carries the strongest pairing
- odd field: one player gets a 1-point bye; nobody gets a second bye
  unless mathematically unavoidable (the app warns if so)

The next round cannot be generated until every result is entered.

### 3. Results
Click `1-0`, `0-1` or `½-½` per board. Click again to clear. Results stay
editable until the next round is generated; after that, edit them from
the **History** page.

### 4. Standings
Live table after every result: Rank, Player, Points, Wins, Draws, Losses,
Byes, plus tie-breaks. Ranking order:

1. Points (win 1, draw ½, bye 1, late-entry bye ½)
2. Buchholz (sum of opponents' scores)
3. Sonneborn-Berger (beaten opponents' scores + ½ × drawn opponents' scores)
4. Number of wins
5. Alphabetical

### 5. History
Every round with pairings and results. Editing a past result instantly
recalculates the standings. Because later rounds were paired using the
old result, the page also offers **Regenerate rounds after round N**
(deletes those rounds' results and lets you re-pair — it asks first).

### 6. Export
- **Standings:** CSV, Excel (.xlsx), PDF
- **Pairings (any round):** CSV, PDF
- **Complete tournament:** one ZIP with tournament info (JSON), every
  round's pairings/results (CSV + PDF), and final standings (CSV, Excel, PDF)

All files are generated locally by the app itself.

---

## Project layout

```
app.py                  entry point (starts the local server)
run.bat                 Windows double-click launcher
tournament/
  swiss.py              Swiss pairing engine + standings/tie-breaks
  db.py                 SQLite persistence (auto-saves every action)
  server.py             localhost HTTP server + JSON API
  exports.py            CSV / XLSX / PDF / ZIP report generation
  pdfgen.py             minimal stdlib PDF writer
  xlsxgen.py            minimal stdlib XLSX writer
  sample.py             sample tournament loader
static/                 the web UI (HTML/CSS/JS, no frameworks)
tests/test_swiss.py     unit tests for the pairing logic
tournament.db           your tournament data (created on first run)
```

## Running the tests

```
python -m unittest discover tests -v
```

The unit tests cover: no-rematch guarantees (up to 500 players / 20 rounds),
bye allocation rules, colour balancing, score-group pairing and floats,
board ordering, Buchholz / Sonneborn-Berger maths, ranking order,
result-editing recalculation, and paused / withdrawn / late-entry players.

Also: `python tests/smoke_e2e.py` (drives the real HTTP server),
`node tests/test_swiss_js.js` and `node tests/test_store_js.js` (browser
version), `python tests/test_exports_js.py` (browser exports).

## Notes & limits

- One tournament at a time. Starting a new one requires deleting the
  current one (Setup page). To archive a finished event first, use
  **Export → complete tournament ZIP**, or copy `tournament.db`.
- 2–500 players, up to 20 rounds (capped so rematch-free pairing stays
  possible for the field size).
- Backup = copy one file (`tournament.db`) while the app is stopped.
