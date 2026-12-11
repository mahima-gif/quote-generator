# Quote Generator with History

A full stack web application built with **Flask**, **SQLite**, and **vanilla HTML/CSS/JavaScript**. The Flask backend fetches random quotes from an external API, validates and deduplicates them in SQLite, and serves a refined editorial workspace displaying the featured quote alongside the 10 most recent quotes.

## Screenshots

### Desktop Workspace
![Quote Generator desktop workspace](screenshots/home.png)

### Resilient Error Handling
![Quote Generator error state](screenshots/error-state.png)

## Built With
- **Backend:** Python 3.12, Flask, `requests`
- **Database:** SQLite (`sqlite3` standard library)
- **Frontend:** Semantic HTML5, Vanilla CSS (custom properties + `prefers-color-scheme`), Vanilla JavaScript (`fetch` API, safe DOM creation via `createElement`/`textContent`)
- **Typography:** Google Fonts ([Fraunces](https://fonts.google.com/specimen/Fraunces), [Inter](https://fonts.google.com/specimen/Inter), [JetBrains Mono](https://fonts.google.com/specimen/JetBrains+Mono))

## Running Locally

### Windows (PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

### macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Then open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

## Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `QUOTE_API_URL` | `https://dummyjson.com/quotes/random` | External quote API endpoint called by Flask. |
| `QUOTE_API_TIMEOUT` | `5` | Request timeout in seconds for the upstream API call. |
| `QUOTE_DB` | `quotes.db` (next to `app.py`) | Path to the SQLite database file. |
| `PORT` | `5000` | Local port for the Flask server. |

## API Reference

| Method & Path | Description | Status Codes |
| :--- | :--- | :--- |
| `GET /` | Serves `static/index.html` | `200` |
| `GET /history` | Returns the last 10 saved quotes, newest first | `200` |
| `POST /quotes/new` | Fetches a quote from the upstream API, saves if new (retries up to 3 times on duplicates), returns updated history | `200`, `502`, `504` |
| Unknown routes | Returns JSON error instead of HTML 404 | `404` |

### Sample Responses

**Success (`200 OK` - New Quote Saved)**
```json
{
  "quote": {
    "text": "Simplicity is the ultimate sophistication.",
    "author": "Leonardo da Vinci",
    "fetched_at": "2026-12-11T13:55:00Z"
  },
  "saved": true,
  "history": [
    {
      "id": 1,
      "text": "Simplicity is the ultimate sophistication.",
      "author": "Leonardo da Vinci",
      "fetched_at": "2026-12-11T13:55:00Z"
    }
  ]
}
```

**Duplicate (`200 OK` - Already in History)**
```json
{
  "quote": {
    "text": "Simplicity is the ultimate sophistication.",
    "author": "Leonardo da Vinci",
    "fetched_at": "2026-12-11T13:55:00Z"
  },
  "saved": false,
  "history": [
    {
      "id": 1,
      "text": "Simplicity is the ultimate sophistication.",
      "author": "Leonardo da Vinci",
      "fetched_at": "2026-12-11T13:55:00Z"
    }
  ]
}
```

**Upstream Error (`502 Bad Gateway` / `504 Gateway Timeout`)**
```json
{
  "error": "We couldn't reach the quote service. Please try again in a moment."
}
```

## Design Decisions

### Why the `UNIQUE` Constraint?
Checking for duplicates in Python with a `SELECT` before `INSERT` is vulnerable to race conditions if two requests arrive at the same time. Defining `UNIQUE(text, author)` directly in SQLite and using `INSERT OR IGNORE` guarantees atomic deduplication at the database layer. Checking `cursor.rowcount == 1` tells Flask reliably whether a new row was inserted or ignored.

### Why a Timeout?
Calling an external API without a `timeout` parameter can cause `requests.get()` to hang indefinitely if the upstream server stalls, exhausting Flask worker threads. Passing `timeout=QUOTE_API_TIMEOUT` bounds every request so the server fails fast and returns a clean JSON `504` response.

## How I Tested It

### Automated API & Persistence Tests (`tests/api_check.py`)
Runs offline against `tests/fake_quote_api.py` using a temporary SQLite database:
```text
[PASS] POST /quotes/new saves quote and updates GET /history
[PASS] Duplicate quote in repeat mode returns saved=false without adding row
[PASS] History limit returns 10 items newest first after >10 distinct quotes
[PASS] Failure mode 'http500' returns friendly JSON 502
[PASS] Failure mode 'timeout' returns friendly JSON 504
[PASS] Failure mode 'badjson' returns friendly JSON 502
[PASS] Failure mode 'missingfields' returns friendly JSON 502
[PASS] Failure mode 'wrongtypes' returns friendly JSON 502
[PASS] Failure modes do not save any rows to history
[PASS] App stays healthy after failures and recovers on next normal request
[PASS] History persists identically across Flask restart with same QUOTE_DB
[PASS] Unknown route returns JSON 404

Summary: 12/12 passed, 0 failed.
```

### Automated Browser UI Tests (`tests/ui_check.py`)
Verified with Playwright (a dev-only test tool, not listed in `requirements.txt`):
- Skeleton placeholders appear while `/history` loads, followed by the empty state on a fresh database.
- Clicking **New quote** disables the button with a spinner and `"Fetching..."` label, then re-enables it and displays the quote, `"Saved to history"`, and the updated history list.
- Duplicate quotes in `repeat` mode show `"Already in your history"` without growing the history list.
- Upstream failures display both a non-blocking toast and an inline notice while keeping the previous quote and history intact, and clicking **Try again** recovers once the API is healthy.
- Quotes containing HTML/special characters (`<b>hi</b>` and `Tom & Jerry <3`) render literally via `textContent` with zero `<b>` elements created.
- History caps at 10 items, persists across page reloads, has no horizontal overflow at `390px` mobile width, applies dark mode colors (`#141413`), and produces zero uncaught JS page errors.

## Project Structure
```text
quote-generator/
├── app.py
├── database.py
├── requirements.txt
├── README.md
├── .gitignore
├── screenshots/
│   ├── home.png
│   ├── error-state.png
│   ├── mobile.png
│   └── dark-mode.png
├── static/
│   ├── index.html
│   ├── app.js
│   └── style.css
└── tests/
    ├── fake_quote_api.py
    ├── api_check.py
    └── ui_check.py
```

## What I Learned
- Why external APIs should be called from the backend (hides upstream details, avoids CORS, allows strict schema validation and database persistence before responding).
- How SQLite's `UNIQUE` constraint + `INSERT OR IGNORE` + `cursor.rowcount` provides race-free deduplication.
- How CSS specificity (such as `display: inline-flex` on buttons) can override the HTML `[hidden]` attribute unless explicitly handled.

## Ideas for Improvement
- **Favorites:** Allow bookmarking favorite quotes in a dedicated tab or column.
- **Category Filter:** Filter quotes by tag or author when upstream APIs support it.
- **Retry with Backoff:** Add configurable exponential backoff for transient 5xx responses.

## Credits
- Quotes API: [DummyJSON Quotes](https://dummyjson.com/quotes/random)
- Fonts: [Fraunces](https://fonts.google.com/specimen/Fraunces), [Inter](https://fonts.google.com/specimen/Inter), [JetBrains Mono](https://fonts.google.com/specimen/JetBrains+Mono)
