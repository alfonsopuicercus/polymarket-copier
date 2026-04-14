# polymarket-copier

Copy-trade Polymarket wallets with:
- a Textual bot (`bot.py`) for live terminal monitoring/polling
- a FastAPI dashboard (`dashboard.py`) for web control/analytics
- SQLite state (`polymarket.db`) for crash recovery and shared runtime state

Both processes share the same SQLite DB in WAL mode.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and `config.yaml`.

## Running

```bash
python bot.py        # terminal TUI + poll loop
python dashboard.py  # web dashboard on http://localhost:8080
```

## Configuration

Edit `config.yaml`:

```yaml
wallets:
  - address: "0xABC..."
    label: "whale_1"
    copy_ratio: 0.5       # copy 50% of their trade size

settings:
  poll_interval_seconds: 30
  min_trade_usdc: 20.0
  max_trade_usdc: 200.0
  db_path: "polymarket.db"
  copy_sides: [BUY]
  dry_run: true
```

## Project layout

```
polymarket-copier/
├── bot.py
├── dashboard.py
├── web/
│   ├── server.py
│   └── dashboard.html
└── copier/
    ├── db.py
    ├── config.py
    ├── tracker.py
    ├── paper.py
    ├── scout.py
    └── executor.py
```
