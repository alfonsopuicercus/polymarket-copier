from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from copier.db import DB

DATA_API = "https://data-api.polymarket.com"


@dataclass
class ScoutCandidate:
    address: str
    profit_usdc: float
    win_rate: float
    trade_count: int
    last_active: float
    score: float


def _normalize(value: float, low: float, high: float) -> float:
    if high <= low:
        return 0.0
    return max(0.0, min(1.0, (value - low) / (high - low)))


def recency_score(last_active: float, now: float | None = None) -> float:
    now_ts = now if now is not None else time.time()
    age_days = max(0.0, (now_ts - last_active) / 86400.0)
    if age_days <= 7:
        return 1.0
    if age_days >= 30:
        return 0.0
    return 1.0 - ((age_days - 7.0) / 23.0)


def compute_scores(wallet_rows: list[dict], now: float | None = None) -> list[ScoutCandidate]:
    if not wallet_rows:
        return []
    profits = [float(w.get("profit_usdc", 0.0)) for w in wallet_rows]
    wins = [float(w.get("win_rate", 0.0)) for w in wallet_rows]
    pmin, pmax = min(profits), max(profits)
    wmin, wmax = min(wins), max(wins)

    scored: list[ScoutCandidate] = []
    for row in wallet_rows:
        profit = float(row.get("profit_usdc", 0.0))
        win_rate = float(row.get("win_rate", 0.0))
        last_active = float(row.get("last_active", 0.0))
        score = (
            0.4 * _normalize(profit, pmin, pmax)
            + 0.4 * _normalize(win_rate, wmin, wmax)
            + 0.2 * recency_score(last_active, now=now)
        )
        scored.append(
            ScoutCandidate(
                address=str(row["address"]).lower(),
                profit_usdc=profit,
                win_rate=win_rate,
                trade_count=int(row.get("trade_count", 0)),
                last_active=last_active,
                score=score,
            )
        )
    scored.sort(key=lambda c: (c.score, c.profit_usdc), reverse=True)
    return scored


def fetch_leaderboard(limit: int = 200, timeout: float = 20.0) -> list[dict]:
    resp = httpx.get(
        f"{DATA_API}/leaderboard",
        params={"limit": limit, "window": "monthly"},
        timeout=timeout,
    )
    resp.raise_for_status()
    payload = resp.json()
    if isinstance(payload, dict):
        data = payload.get("users") or payload.get("data") or []
        return list(data)
    return list(payload)


def run_scout(db: DB, limit: int = 200) -> list[dict]:
    now = time.time()
    rows = fetch_leaderboard(limit=limit)
    normalized_rows = []
    for row in rows:
        normalized_rows.append(
            {
                "address": row.get("address") or row.get("user") or "",
                "profit_usdc": float(row.get("profit_usdc") or row.get("profit") or 0.0),
                "win_rate": float(row.get("win_rate") or row.get("winRate") or 0.0),
                "trade_count": int(row.get("trade_count") or row.get("trades") or 0),
                "last_active": float(row.get("last_active") or row.get("lastActive") or now),
            }
        )
    scored = compute_scores(normalized_rows, now=now)
    for candidate in scored:
        db.upsert_scout_result(
            {
                "address": candidate.address,
                "score": candidate.score,
                "profit_usdc": candidate.profit_usdc,
                "win_rate": candidate.win_rate,
                "trade_count": candidate.trade_count,
                "last_active": candidate.last_active,
                "scanned_at": now,
            }
        )
    db.add_log("INFO", f"Scout scan finished with {len(scored)} wallets")
    return [candidate.__dict__ for candidate in scored]
