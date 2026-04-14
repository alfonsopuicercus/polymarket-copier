# polymarket-copier v2 — Design Spec
*2026-04-14*

## Overview

Expand the existing `polymarket-copier` into a full copy-trading system with:
- A terminal TUI (textual) for live monitoring
- A separate browser dashboard for analytics and control
- Paper trading mode to validate before going live
- Automated wallet discovery and scoring
- Full crash recovery via SQLite

---

## Architecture

Two independent processes sharing a single SQLite database (`polymarket.db`):

```
bot.py           TUI + poll loop
dashboard.py     FastAPI web server (port 8080)
                 │
            polymarket.db  (SQLite, WAL mode)
```

**Communication:** both processes read/write the same `polymarket.db` file.  
WAL mode allows concurrent reads and serialised writes without locking.

**Startup:**
```bash
python bot.py          # terminal 1 — TUI + poll loop
python dashboard.py    # terminal 2 — web dashboard
```

---

## File Structure

```
polymarket-copier/
├── bot.py              # Textual TUI + poll loop entry point
├── dashboard.py        # FastAPI web server entry point
├── config.yaml         # wallets, settings, mode (paper/live)
├── .env                # PRIVATE_KEY (never committed)
├── .env.example
├── .gitignore
├── requirements.txt
├── CONTRIBUTING.md
├── copier/
│   ├── db.py           # SQLite schema + all queries
│   ├── config.py       # load config.yaml + .env
│   ├── tracker.py      # poll data-api.polymarket.com per wallet
│   ├── scout.py        # leaderboard fetch + wallet scoring
│   ├── paper.py        # paper trade engine (open/close/PnL)
│   └── executor.py     # live order placement via py-clob-client
├── web/
│   ├── server.py       # FastAPI routes + SSE log stream
│   └── dashboard.html  # single-file tabbed dashboard
└── docs/
    ├── architecture.md
    └── CONTRIBUTING.md
```

---

## SQLite Schema

Database file: `polymarket.db`, WAL mode, `check_same_thread=False`.

```sql
-- Tracked wallets
CREATE TABLE IF NOT EXISTS wallets (
    address     TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    copy_ratio  REAL NOT NULL DEFAULT 1.0,
    active      INTEGER NOT NULL DEFAULT 1,
    added_at    REAL NOT NULL,  -- unix seconds
    last_seen   REAL            -- unix seconds of last processed trade, NULL if never polled
);

-- Runtime settings (key-value, overrides config.yaml at runtime)
-- Key: "mode"  → value: "paper" | "live"
-- Key: "poll_interval" → value: "30"
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Every trade seen from tracked wallets (deduped by tx_hash)
CREATE TABLE IF NOT EXISTS observed_trades (
    id          TEXT PRIMARY KEY,  -- tx_hash or generated uuid
    wallet      TEXT NOT NULL,
    timestamp   REAL NOT NULL,
    asset_id    TEXT NOT NULL,
    condition_id TEXT,
    side        TEXT NOT NULL,     -- BUY | SELL
    price       REAL NOT NULL,
    size_usdc   REAL NOT NULL,
    size_shares REAL NOT NULL,
    outcome     TEXT,
    copied      INTEGER NOT NULL DEFAULT 0
);

-- Open paper positions
CREATE TABLE IF NOT EXISTS paper_positions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    wallet_label TEXT NOT NULL,
    asset_id    TEXT NOT NULL,
    condition_id TEXT,
    side        TEXT NOT NULL,
    entry_price REAL NOT NULL,
    shares      REAL NOT NULL,
    cost_usdc   REAL NOT NULL,
    opened_at   REAL NOT NULL
);

-- Closed paper trades with realised PnL
CREATE TABLE IF NOT EXISTS paper_trades (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    position_id  INTEGER,
    wallet_label TEXT NOT NULL,
    asset_id     TEXT NOT NULL,
    side         TEXT NOT NULL,
    entry_price  REAL NOT NULL,
    exit_price   REAL NOT NULL,
    shares       REAL NOT NULL,
    pnl          REAL NOT NULL,
    opened_at    REAL NOT NULL,
    closed_at    REAL NOT NULL
);

-- Rolling log (last 5000 entries, oldest pruned automatically)
CREATE TABLE IF NOT EXISTS log_entries (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    level     TEXT NOT NULL,   -- INFO | WARN | ERROR | COPY | SKIP | POLL
    message   TEXT NOT NULL
);

-- Latest scout results
CREATE TABLE IF NOT EXISTS scout_results (
    address     TEXT PRIMARY KEY,
    score       REAL NOT NULL,
    profit_usdc REAL NOT NULL,
    win_rate    REAL NOT NULL,
    trade_count INTEGER NOT NULL,
    last_active REAL NOT NULL,
    scanned_at  REAL NOT NULL
);
```

---

## Terminal TUI (`bot.py`)

Built with `textual`. Layout B: left sidebar + full-height scrolling log.

**Left sidebar (fixed width ~22 chars):**
- Mode badge: `[PAPER]` or `[LIVE]`
- PnL (green if positive, red if negative)
- Win rate %
- Total trades
- Active wallets count
- Last poll time

**Right panel (full height):**
- Scrolling log, colour-coded by level:
  - Green `[COPY]` — trade copied
  - Yellow `[SKIP]` — trade filtered out
  - Red `[ERR]` — error
  - Dim `[POLL]` — poll heartbeat
- Auto-scrolls to bottom on new entries
- Shows last 200 lines

**Refresh:** reads `log_entries` and aggregated stats from DB every 2 seconds.  
**Keybindings:** `q` quit, `p` toggle paper/live mode.

---

## Browser Dashboard (`dashboard.py`)

Built with FastAPI, single HTML file served at `/`. Tabbed layout B.

**Tabs:**

1. **Overview** — 4 stat cards (PnL, win rate, positions, trades) + sparkline PnL chart + open positions table + recent activity feed (auto-refresh every 10s)
2. **Scout** — "Run Scout" button + ranked wallet table (score, total PnL, win rate, trade count, last active) + "Track" button per row to add to config + DB
3. **Trades** — full `paper_trades` + `observed_trades` table, filterable by wallet / side / date
4. **Settings** — toggle paper/live, add wallet (address + label + copy_ratio), remove wallet, set poll interval and min/max trade size

**API endpoints:**
```
GET  /api/stats         → PnL, win rate, trade count, positions count
GET  /api/positions     → open paper_positions with unrealised PnL
GET  /api/trades        → recent observed + paper trades
GET  /api/wallets       → tracked wallets with per-wallet stats
GET  /api/scout         → latest scout_results
POST /api/scout/run     → trigger scout scan
POST /api/wallets       → add wallet
DELETE /api/wallets/:addr → remove wallet
GET  /stream/logs       → SSE stream from log_entries (new rows since last id)
```

Dark theme (bg `#0f172a`), Tailwind CSS via CDN, vanilla JS, no build step.

---

## Paper Trading (`copier/paper.py`)

Default mode (`dry_run: true` in config or mode=paper in DB settings).

**Open position:** when a copy event fires → insert into `paper_positions`.  
**Close position:** when tracked wallet fires a SELL on same `asset_id` → fetch current midpoint from `clob.polymarket.com/midpoints?token_id=ASSET_ID` → compute PnL → move to `paper_trades`.  
**Unrealised PnL:** fetched on demand for dashboard positions table.

**Switch to live:** set `mode: live` in Settings tab → writes to a `settings` table in DB → bot picks up on next poll cycle.

---

## Wallet Scout (`copier/scout.py`)

Triggered manually from dashboard Settings/Scout tab.

1. `GET https://data-api.polymarket.com/leaderboard?limit=200&window=monthly`
2. For each wallet: fetch recent trade count from `activity` endpoint
3. Score = `0.4 × norm(profit) + 0.4 × norm(win_rate) + 0.2 × recency_score`
   - `recency_score = 1.0` if traded in last 7 days, else decays linearly to 0 at 30 days
4. Write results to `scout_results` table
5. Dashboard Scout tab displays ranked list

---

## Recovery

- All state is in `polymarket.db` — restart either process at any time without data loss
- `last_seen` timestamp stored in `wallets.last_seen` — poll loop never re-copies old trades
- Runtime mode (`paper`/`live`) stored in `settings` table — survives restarts, overrides `config.yaml`
- Poll loop retries with exponential backoff (1s → 60s) on API errors, logs each attempt
- TUI reconnects to DB on startup, resumes from last state

---

## GitHub + Obsidian

**GitHub:** `alfonsopuicercus/polymarket-copier`
- Commit after each feature (db schema, TUI, dashboard, paper trading, scout)
- `CONTRIBUTING.md`: setup guide, required API keys, how to add a new strategy, how to run tests
- `docs/architecture.md`: system diagram, data flow, component descriptions

**Obsidian:** note created at `~/Library/Mobile Documents/iCloud~md~obsidian/Documents/PARA Vault/Projects/polymarket-copier.md`
- Links to GitHub repo
- Current status, what's working, what's next
- Key config values (wallet sources, API endpoints)

---

## Dependencies

```
textual>=0.61.0          # TUI
fastapi>=0.110.0         # web server
uvicorn>=0.29.0          # ASGI server
sse-starlette>=1.8.0     # SSE log stream
httpx>=0.27.0            # async HTTP
py-clob-client>=0.19.0   # Polymarket order placement
pyyaml>=6.0              # config
python-dotenv>=1.0.0     # .env loading
```

---

## Out of Scope (v2)

- Automatic live trading without paper validation first
- Multiple exchange support
- Mobile app
- Market resolution tracking (positions auto-close at 1.0/0.0)
