# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

PoE Price Check — a Windows-only overlay tool for Path of Exile 2. It screenshots the screen, OCRs item names with the built-in Windows OCR, matches them against poe.ninja prices, and draws the prices next to each item in a transparent click-through overlay. It is a Python re-implementation (feature-by-feature) of PoeAncientsPriceHelper.

All comments, docstrings, UI strings, and docs are in **Thai** — keep that convention when editing.

## Commands

```bash
py run.py                                  # run the full overlay app
py run.py --selftest                       # verify OCR works (must print "SELFTEST OK")
py -m unittest discover -s tests -v        # run all tests (offline: no network, no screen)
py -m unittest tests.test_matcher -v       # run a single test module
py -m poe_price "Conquerors of Wraeclast" -s "Divine Orb"   # CLI price lookup (no overlay)
py -m poe_price.scan "Conquerors of Wraeclast"     # capture screen -> OCR -> prices in terminal
py -m poe_price.market                             # market summary; also: buy NAME QTY / trades / sell ID
```

Build (.exe): double-click `build.bat` (onefile) or `build-onedir.bat` (onedir + zip + SHA256 — flagged far less by antivirus). Requires Python 3.13 on Windows 10/11.

Release: bump `__version__` in `poe_price/__init__.py`, update `.github/whats-new.md` (this version's changelog section, replacing the previous one), commit, then push a `v*` tag — `.github/workflows/release.yml` tests, builds (onedir), zips, attests provenance, and publishes the GitHub Release using `.github/release-template.md` as the body. If PyInstaller flags change, update BOTH `build-onedir.bat` and the workflow.

## Hard build constraints

- Build from `run.py`, **not** `poe_price/app.py` — building from app.py breaks relative imports.
- `--collect-all winrt` is mandatory or OCR silently breaks in the .exe.
- `--windowed` builds log to `%LOCALAPPDATA%\PoePriceHelper\log.txt` (config JSON lives there too).

## Architecture

Two strictly separated layers:

1. **Price core** (`models.py`, `normalizer.py`, `client.py`, `matcher.py`, `repository.py`) — **zero dependencies**, pure stdlib. Fetches 14 categories from the poe.ninja PoE2 exchange API plus uniques/precursor tablets from the stash item-overview API (`ItemPrice`, indexed in `PriceSnapshot.uniques`/`.tablets`), normalizes names, fuzzy-matches OCR output. `PriceRepository` is the public entry (cache + auto-refresh per category when poe.ninja's CDN cache expires — `max-age − Age`, else 30 min, clamped 60 s–30 min — with ETag/304 and failures keeping the old data; `get`/`match` — `match` memoizes results per snapshot, bounded by `MATCH_CACHE_MAX`). Fuzzy matching uses a capped `levenshtein(a, b, max_dist)` that stops once a pair can no longer beat the best score (same results, ~4× faster). The F9 worker writes per-stage timings (capture / OCR / match, `scan.timing_text`) at the top of `last_scan.txt`. Exchange lines also carry `sparkline`/`volumePrimaryValue` and item lines `sparkLine`/`listingCount` → `PriceEntry.change_pct/change_days/volume_divine`, shown by `quote.market_line` in the Ctrl+C popup. Keep this layer dependency-free.
2. **Windows layer** — screen capture via raw ctypes/GDI (`capture.py`), OCR via the official Microsoft `winrt-*` bindings (`ocr/`, pluggable engine behind `ocr/base.py`), overlay via tkinter + ctypes window styles (`overlay.py`), global hotkeys via `RegisterHotKey` (`hotkeys.py`). `scan.py` chains capture → OCR → match. `trade.py` (stdlib; opt-in) prices precursor-tablet mods via trade2 search/fetch with a header-driven `RateLimiter` and 1h cache; runs on a worker thread, results return via the queue. Ctrl+C mode: `clipboard.py` (sequence number + cursor via ctypes) → Tk `clipboard_get` → `item_text.py` (pure parser of the game's item copy text) → `quote.py` (pure pricing) → popup via `Overlay.draw_quote_panel`. Market & paper trading (F8 → button): `history.py` appends a currency price point per new snapshot (repo `on_update` callback, own lock; jsonl per league, 30 days), `market.py` (pure ranking + CLI), `paper.py` (`PaperBook`, P/L vs holding divine/exalted), `market_window.py` (ttk window, polls `repo.generation`). Auto-scan (opt-in `auto_scan`, off by default; F9 then toggles it): `autoscan.py` (pure) samples a cheap luminance `signature` of each capture and `AutoScanPolicy` OCRs only when the screen differs from the last scan AND is stable between glances, spaced by max(1.5 s, 4×scan cost); big changes hide stale labels; `same_rows` (±6 px) avoids redraws; pauses unless `capture.foreground_title()` starts with "Path of Exile". Policy state is touched only by the worker (serialized by `_busy`); results return as `("auto", (gen, kind, rows, msg))`. `Overlay.render`/`clear_labels` keep the Ctrl+C popup (tag `quote`). Stash search (F8 → button): `stash_search.py` (pure; own `range_regex`/`at_least` number regexes, 250-char limit) + `search_window.py`, which only copies to the clipboard on the user's click — never pastes or types into the game. Clickable windows (settings, help, market, stash search) share the dark/gold ttk theme in `theme.py` (`theme.apply(win)` — keeps font refs on the window; Tk fonts vanish when GC'd). Paper trading only records numbers — it must never trade or send input to the game. `app.py` wires everything.

The only third-party deps in the whole project are the `winrt-*` OCR bindings.

### Rules that cross files (easy to break)

- **Threading:** tkinter lives on the main thread ONLY. Hotkey/worker threads communicate back exclusively through a `queue.Queue` that Tk polls with `root.after`. Never touch Tk objects from another thread.
- **DPI:** `set_dpi_aware()` must be called **before** creating Tk (done in `App.__init__`), otherwise capture/overlay coordinates diverge on scaled displays.
- **Overlay window styles:** `WS_EX_TRANSPARENT` (click-through) + `WS_EX_NOACTIVATE` (never steals focus from the game) are load-bearing safety properties documented in SECURITY.md — don't remove them.
- **Matching order:** gem (type+level pinned) → exact (currency) → unique (name or name+base; picks variant, `approx` when ambiguous/low listings) → precursor tablet (bare base = price range, magic name = Magic) → prefix (≥10 chars) → fuzzy Levenshtein (>0.84; uniques need ≥8 chars and >0.88), plus OCR digit-confusion fixes (1↔l/I) in `parse_quantity`. `scan._pin_unique_bases` pins a unique's variant from the base line under it. `scan._skip_tooltips` (via `tooltip.py`) finds item tooltips by marker lines (`Stack Size:`, `Requires:` …), keeps only the tooltip's header line and skips its body plus lines it covers or cuts (`method="tooltip"`). Tests in `tests/` encode this behavior.

### Security posture (from SECURITY.md — preserve it)

The program only screenshots, OCRs, reads the clipboard after the player's own Ctrl+C, and talks HTTPS to poe.ninja (`client.py`) — plus the official GGG trade API on www.pathofexile.com (`trade.py`; Currency Exchange order books in `exchange.py`) only when the user opts in (`trade_lookup`, off by default) and only on an explicit user action (Ctrl+C on a tablet, or a button/CLI command in the market window), rate-limited per GGG's headers, no cookies/session, no browser impersonation (a 403 is reported, with a link to open the page in the browser), read-only (never places orders). Don't add other hosts. It must never read/write game memory, inject/hook, send input to the game, sniff packets, add telemetry, or download-and-execute code. New features must stay inside "read-only screen overlay".

## Tests

`unittest` (stdlib, no pytest). Tests are offline by design — no network calls, no screen capture; API responses are faked. New tests must follow this.
