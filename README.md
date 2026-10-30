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
| Website on this PC | `python scripts/dev_server.py`, then open http://127.0.0.1:8000 (`PORT=8765` for another port) |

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
  pipeline.py        loading and scoring one stock without a window (shared by the app and the website)
  ui/                app.py (main window) + one module per tab or area
  web/api.py         the website's API (FastAPI)
public/              the website's pages (index.html, app.js, style.css - no build step)
app.py               Vercel entry point for the website
web_data/            the website's shared data, refreshed every weekday night
scripts/             nightly.py (the nightly scan), dev_server.py (website preview)
tests/               automated tests (pytest)
```

The window class is assembled from one "mixin" per tab (`ui/app.py`). To change a tab, open its module under `ui/`. To change where data comes from, open the matching module under `sources/`.

## The website (Vercel)

The same 13 tabs run as a public website with no sign-in. The Python API (`stock_analyzer/web/api.py`) reuses the app's data sources and scoring; the pages in `public/` only fetch and draw.

| Part | Where it runs |
|---|---|
| Pages | Vercel's CDN serves `public/` |
| API (`/api/...`) | one Vercel Function, Mumbai region (`vercel.json`). Answers are cached at the CDN, so many visitors share one data fetch. |
| Daily Top 20 and score back-test | GitHub Actions every weekday 22:30 UTC (`.github/workflows/nightly.yml` runs `scripts/nightly.py`). A full scan takes about 20 minutes, longer than a Vercel request may run (5 minutes). The job commits `web_data/` and Vercel redeploys. "Run workflow" on GitHub starts one by hand. |
| Watchlist, settings, a visitor's AI key | the visitor's own browser (localStorage). A key is sent only with that visitor's AI requests and never stored on the server. |

Vercel setting to add once (Project → Settings → Environment Variables): `SEC_CONTACT` = `Your Name you@example.com`. SEC asks every request to name a contact (Shareholding 13F/N-PORT history, US backlog).

Good to know:

- nseindia.com and bseindia.com sometimes refuse cloud servers. The app then uses its fallbacks (Yahoo for prices, screener.in / stockscans for fundamentals and orders); the freshness line on the Overview names the source that answered.
- The first visit to a US stock's Shareholding history takes 20-50 seconds (SEC filings); it is then cached for 12 hours.
- Vercel's free plan is for non-commercial use, and the data providers' terms apply to a public site.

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

## History and old versions

The project is a git repository. `stock_analyzer_pro_v3_5_1.fixed.py` is only a launcher for the package.

The old single-file versions (`...fixed.py.before-split.bak` and the other `.bak` files), the two `.tar.gz` snapshots and the old `samples/` scripts were removed from the folder. They are kept in the first commit, `e2163f1`. To get one back:

```
git checkout e2163f1 -- stock_analyzer_pro_v3_5_1.fixed.py.before-split.bak
```
