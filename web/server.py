from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from copier.config import load_config
from copier.db import DB
from copier.scout import run_scout

app = FastAPI(title="polymarket-copier dashboard")
_config = load_config("config.yaml")
_db = DB(_config.settings.db_path)


class WalletPayload(BaseModel):
    address: str
    label: str
    copy_ratio: float = 1.0


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return Path("web/dashboard.html").read_text()


@app.get("/api/stats")
def api_stats() -> dict:
    return _db.get_stats()


@app.get("/api/positions")
def api_positions() -> list[dict]:
    return _db.get_open_positions()


@app.get("/api/trades")
def api_trades(limit: int = 200) -> dict:
    return {
        "paper_trades": _db.get_paper_trades(limit=limit),
        "observed_trades": _db.get_observed_trades(limit=limit),
    }


@app.get("/api/wallets")
def api_wallets() -> list[dict]:
    return _db.get_wallets(active_only=False)


@app.post("/api/wallets")
def api_add_wallet(payload: WalletPayload) -> dict:
    _db.add_wallet(payload.address, payload.label, payload.copy_ratio)
    _db.add_log("INFO", f"Wallet added: {payload.label} ({payload.address[:10]})")
    return {"ok": True}


@app.delete("/api/wallets/{address}")
def api_delete_wallet(address: str) -> dict:
    wallet = _db.get_wallet(address)
    if wallet is None:
        raise HTTPException(status_code=404, detail="wallet not found")
    _db.remove_wallet(address)
    _db.add_log("INFO", f"Wallet removed: {wallet['label']} ({address[:10]})")
    return {"ok": True}


@app.get("/api/scout")
def api_scout() -> list[dict]:
    return _db.get_scout_results()


@app.post("/api/scout/run")
def api_scout_run() -> dict:
    results = run_scout(_db)
    return {"ok": True, "count": len(results)}


@app.get("/api/settings")
def api_settings() -> dict:
    mode = _db.get_setting("mode", "paper")
    poll_interval = int(_db.get_setting("poll_interval", str(_config.settings.poll_interval_seconds)))
    return {"mode": mode, "poll_interval": poll_interval}


class SettingsPayload(BaseModel):
    mode: str
    poll_interval: int


@app.post("/api/settings")
def api_set_settings(payload: SettingsPayload) -> dict:
    if payload.mode not in {"paper", "live"}:
        raise HTTPException(status_code=400, detail="mode must be paper or live")
    _db.set_setting("mode", payload.mode)
    _db.set_setting("poll_interval", str(max(1, payload.poll_interval)))
    _db.add_log("INFO", f"Settings updated: mode={payload.mode}, poll={payload.poll_interval}s")
    return {"ok": True}


@app.get("/stream/logs")
async def stream_logs() -> EventSourceResponse:
    async def event_gen():
        last_id = 0
        while True:
            rows = _db.get_logs(since_id=last_id, limit=200)
            for row in rows:
                last_id = row["id"]
                yield {
                    "event": "log",
                    "id": str(row["id"]),
                    "data": row,
                }
            await asyncio.sleep(1.0)

    return EventSourceResponse(event_gen())
