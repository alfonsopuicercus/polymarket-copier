# Contributing

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Fill `.env` with `PRIVATE_KEY` for live trading. Keep `dry_run: true` while developing.

## Run

```bash
python bot.py
python dashboard.py
```

## Tests

```bash
pytest -q
```

## Development notes

- Shared state lives in SQLite (`polymarket.db`).
- Runtime mode is in DB setting `mode` (`paper`/`live`), so restarts keep mode.
- Add new strategy logic in `copier/executor.py` and/or `copier/paper.py`.
