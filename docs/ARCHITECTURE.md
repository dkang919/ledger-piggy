# How it works

```
statements/  (your PDF and CSV files)                 web/index.html  (the whole screen, one file)
      │                                                      ▲  │
      ▼                                                      │  │ google.script.run.getLedger() …
ledger/importers/*.py  ── detect() / parse() ──┐             │  ▼
                                               ▼        POST /api/<name>  (127.0.0.1 only)
                                        ledger/app.py  ──────────────────────────────
                                               │  rules.py (line kind, merchant, category)
                                               │  portfolio.py (positions, prices, returns)
                                               ▼  llm.py (optional local AI), auth.py (optional login)
                                        data/ledger.duckdb  (DuckDB, one file)
```

## Pieces

| File | What it does |
|---|---|
| `ledger/app.py` | The server (Python's `http.server`, no framework) and every API call the screen makes. Reads new files on start and when the screen opens. |
| `ledger/importers/` | One file per format, each in one of three categories: bank, brokerage, company benefits. See [WRITING_IMPORTERS.md](WRITING_IMPORTERS.md). |
| `ledger/rules.py` | Pure functions: the kind of a line (purchase, transfer, payroll…), the merchant name, built-in category keywords, your rules from Settings. |
| `ledger/portfolio.py` | Rebuilds daily positions and values from investment activity and holdings; downloads prices (Yahoo Finance) and USD/CAD (Bank of Canada). |
| `ledger/llm.py` | "Ask Piggy": a local model (Ollama) answers questions by calling read-only lookups. See [LOCAL_AI.md](LOCAL_AI.md). |
| `ledger/auth.py` | Optional second step before the screen opens: a code sent to your Slack. See [PRIVACY.md](PRIVACY.md). |
| `web/index.html` | The screen: plain HTML, CSS and JavaScript in one file. No build step, no framework, no CDN. Korean and English. |
| `tools/` | `make_samples.py` (the files in `samples/`), `make_demo.py` (a made-up ledger), `build_static.py` (a read-only page from a ledger: the web demo). |
| `tests/test_ledger.py` | Rules, importers, the whole app on the samples, the demo and the static page. |

## The screen talks to the server like Apps Script

The screen calls `google.script.run.withSuccessHandler(fn).getLedger()`. The app started as a Google
Apps Script project; a small shim (`SHIM` in `app.py`) turns each call into `POST /api/getLedger`
with the arguments as JSON, and the answer comes back as `{"ok": true, "value": …}`. Each call runs in
one database transaction. The static demo replaces the shim with one that answers from a saved copy.

Most of the analysis runs in the browser: `getLedger` returns every transaction (date, merchant,
amount per category) plus investment, net worth and plan series once, and every chart and card is
computed from that. Changing a date range never asks the server again.

## Data

| Table | Holds |
|---|---|
| `statements` | one row per bank/card statement read (or a file that failed, with the reason) |
| `lines` | every statement line, with its kind, category, and status: `imported` (a transaction), `new` (waits for you), `ignored` (transfers, card payments), `duplicate` (seen in another file) |
| `transactions`, `items` | what the analysis counts; one transaction can be split over categories |
| `overrides`, `category_log` | your merchant rules and the history of category changes |
| `settings` | your settings (also kept in `data/settings.json`, so they survive a rebuilt database) |
| `inv_accounts`, `inv_activity`, `inv_snapshots`, `inv_files` | brokerage: investment accounts, activity rows, holdings checkpoints, files read |
| `plan_periods`, `plan_files` | company benefits statements |
| `prices`, `fx` | downloaded daily closes and USD/CAD, refreshed at most once an hour |

To start over, stop the app and delete `data/ledger.duckdb`; everything is read again from
`statements/` and your settings come back from `data/settings.json`. A copy of the database is kept in
`data/backup/` each day (the last 14).

## Net worth

- Bank cash and card balances are rebuilt day by day from each account's latest closing balance and its
  lines, and checked against every statement's closing balance.
- Investments: positions × that day's close (+ broker cash), in CAD.
- Company benefits: the latest statement's closing value, carried forward until the next one.

## Static pages

`tools/build_static.py` runs the read calls once (`getBootstrap`, `getLedger`, `listBank`, …), writes
the answers into a copy of `web/index.html`, and replaces the shim with one that answers from that copy.
Changes are refused with a "demo" message; settings changes last until the page is closed. The
GitHub Pages demo is this page built from `tools/make_demo.py`'s made-up ledger.

Do not build a static page from your own data and put it online: it contains every transaction.
