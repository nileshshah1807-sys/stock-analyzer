# DR. NILESH SHAH - STOCK ANALYZER (v3.5.2)

Desktop stock analyzer for US and Indian (NSE/BSE) markets. It has 13 tabs, including Charts, Score, Forecast, the Daily Top 20 scan, Shareholding, Business Orders and PDF reports.

## What is new in 3.5.2

- **One P/E per Indian company.** The scored P/E is the consolidated figure from screener.in; when that is missing it is NSE's, then BSE's, then Yahoo's. The Fundamental tab names the source and lists what the others report.
- **Score back-test** (Top 20 tab, "Score Back-test" button). It replays the price-based half of the score at past month-ends and shows what each fifth of the stocks did next, and it tracks how the picks of your saved scans have done since.
- **Scans survive a restart.** The last scan is restored with its date and time; every scan is also added to a history for the track record.
- **BSE-only companies are scanned.** Where Yahoo has no history, companies of Rs 250 crore or more are read from bseindia.com's own data.
- **Home movers** come from the 300 largest US companies and the NIFTY 200 members, each company once.
- **Faster loading.** A stock's price history, fundamentals and news are fetched side by side.
- **Indian formats.** Market cap in crores ("Rs16,00,764 Cr"), Debt/Equity as a ratio ("0.45x").
- **PDF cover** shows the live quote, as the Overview does.

## Run it

| How | Command |
|---|---|
| Windows app (no Python needed) | double-click `dist\DrNileshShah-StockAnalyzer.exe` |
| From source | `python stock_analyzer_pro_v3_5_1.fixed.py` or `python -m stock_analyzer` |

First-time setup for running from source: `python -m pip install -r requirements.txt`.
The `openai` and `google-genai` packages are optional. Without them, or without an API key, the AI Summary and Chat tabs use the built-in local engine.

## Where things are

```
stock_analyzer/
  config.py          constants: version, tickers, scan sizes, score weights
  logsetup.py        log file + warning / crash capture
  browser_http.py    browser-grade HTTP for nseindia.com / bseindia.com (they block plain Python requests)
  storage.py         settings (API keys in Windows Credential Manager), offline cache, watchlist, backups
  utils.py, theme.py, ai.py (OpenAI / Gemini + local sentiment), reports.py (PDFs), scanner.py (Top 20 engine)
  scan_store.py      saved scans: last scan, scan history, last back-test
  sources/           one module per data source: yahoo, india (NSE/BSE), exchanges (symbol masters),
                     symbols (Yahoo symbol <-> exchange code), prices, sec, shareholding, orders,
                     news, market, calendars
  analysis/          indicators, scoring (fundamental / technical / momentum / risk / beta), forecast,
                     backtest (score replay + track record)
  ui/                app.py (main window) + one module per tab or area
tests/               automated tests (pytest)
```

The window class is assembled from one "mixin" per tab (`ui/app.py`). To change a tab, open its module under `ui/`. To change where data comes from, open the matching module under `sources/`.

## Where the Indian data comes from

| Data | First choice | Fallbacks |
|---|---|---|
| Live price, P/E, industry | nseindia.com / bseindia.com quote APIs | the listing on the other exchange, then Yahoo |
| Daily price history | Yahoo Finance | nseindia.com official history (full OHLC), then bseindia.com (closes only) |
| P/E (the one that is scored) | screener.in, consolidated accounts | nseindia.com, then bseindia.com, then Yahoo |
| ROE, margins, growth | screener.in | Yahoo |
| Sector label | NSE index-constituent files (about 750 companies) | the exchange quote of the stock itself |

Two things to know when a source "stops working":

- NSE and BSE reject plain Python requests (HTTP 403). The app reaches them through `browser_http.py`, which needs the `curl_cffi` package (installed with yfinance).
- Yahoo lists BSE stocks by scrip ID (`RELIANCE.BO`), not by scrip code (`500325.BO`). The app keeps the code as its own ticker and translates in `sources/symbols.py`.

## Tests

Install the tools once with `python -m pip install -r requirements-dev.txt`.

| Command | What runs | Time |
|---|---|---|
| `python -m pytest` | everything offline (285 tests) | ~2-3 min |
| `python -m pytest -m "not gui"` | skips the window tests | ~50 s |
| `python -m pytest -m live` | 7 probes against the real websites (Yahoo, NSE/BSE, SEC, screener.in) | ~15 s |

Run the `live` probes first when data looks wrong: a failing probe names the website that changed.

The tests are built to be safe:

- They never touch your real data. Settings, cache and logs go to a throwaway temp folder, and any API key a test saves goes to that folder, never to Windows Credential Manager.
- Offline tests cannot reach the internet. Any network call a test didn't stub fails at once.
- Window (`gui`) tests open windows off-screen. Nothing pops up.
- The contrast test opens every tab in all six themes and fails if any text drops below a 3:1 contrast ratio.
- An error inside a worker thread fails the test instead of being printed and ignored.

The `samples/e2e_*.py` scripts are the originals these tests were ported from. They target the old single-file build (kept as `stock_analyzer_pro_v3_5_1.fixed.py.before-split.bak`) and a Linux path, so use `tests/` from now on.

## Build the Windows .exe

Double-click `build_exe.bat`. It runs the offline tests first and builds only if they pass. The result is `dist\DrNileshShah-StockAnalyzer.exe`:

- one file, about 105 MB, that runs on any 64-bit Windows 10/11 PC without Python
- the build takes about 4 minutes
- the build recipe is `stock_analyzer.spec`
- the first start takes a few extra seconds while it unpacks and builds its font cache

## Files the app keeps

All under `%USERPROFILE%\.stock_analyzer_cache`:

| File | What it holds |
|---|---|
| `settings.json`, `watchlist.json` | your settings and watchlist (API keys are in Windows Credential Manager, not here) |
| `symbol_master.json` | the exchange lists, refreshed daily |
| `top20_last_scan.json` | the last Top 20 scan, restored at start-up |
| `top20_history.json` | every scan's picks with prices and index levels - the track record is computed from it |
| `score_backtest.json` | the last score back-test |
| `logs\stock_analyzer.log` | the log |

Deleting any of them is safe; the app rebuilds what it needs.

## Logs (troubleshooting)

Warnings and every uncaught error go to
`%USERPROFILE%\.stock_analyzer_cache\logs\stock_analyzer.log`. The file rotates at 2 MB and keeps 5 old files. This covers the main window, background threads and button handlers. To find it, open **Settings → Open log folder**.

## Backups of the old single file

| File | What it is |
|---|---|
| `stock_analyzer_pro_v3_5_1.fixed.py` | now only a launcher for the package |
| `...fixed.py.before-split.bak` | the complete single-file app before the split |
| `...fixed.py.before-10-15.bak`, `...fixed.py.bak` | earlier backups |
| `stock_analyzer.before-deepscan-2026-10-01.tar.gz` | the package and tests before the October 2026 bug-fix pass |
| `stock_analyzer.before-improvements-2026-10-01.tar.gz` | the package and tests before the 3.5.2 improvements |
