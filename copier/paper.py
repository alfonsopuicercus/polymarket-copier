from __future__ import annotations

import logging
import time

import httpx

from copier.db import DB
from copier.tracker import ObservedTrade

logger = logging.getLogger(__name__)


def fetch_midpoint_price(asset_id: str, timeout: float = 10.0) -> float | None:
    try:
        resp = httpx.get(
            "https://clob.polymarket.com/midpoint",
            params={"token_id": asset_id},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.warning("Failed midpoint fetch for %s: %s", asset_id, exc)
        return None

    value = data.get("midpoint")
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class PaperEngine:
    def __init__(self, db: DB) -> None:
        self.db = db

    @staticmethod
    def compute_pnl(side: str, entry_price: float, exit_price: float, shares: float) -> float:
        sign = 1.0 if side.upper() == "BUY" else -1.0
        return (exit_price - entry_price) * shares * sign

    def open_position(
        self,
        wallet_label: str,
        trade: ObservedTrade,
        copied_size_usdc: float,
    ) -> int:
        if trade.price <= 0:
            raise ValueError("trade price must be positive")
        shares = copied_size_usdc / trade.price
        position_id = self.db.open_paper_position(
            wallet_label=wallet_label,
            asset_id=trade.asset_id,
            condition_id=trade.condition_id,
            side=trade.side,
            entry_price=trade.price,
            shares=shares,
            cost_usdc=copied_size_usdc,
            opened_at=trade.timestamp or time.time(),
        )
        self.db.add_log(
            "COPY",
            f"PAPER OPEN {wallet_label} {trade.side} {trade.asset_id[:12]} shares={shares:.2f} @ {trade.price:.3f}",
        )
        return position_id

    def close_matching_position(
        self,
        wallet_label: str,
        sell_trade: ObservedTrade,
        exit_price: float | None = None,
    ) -> dict | None:
        if sell_trade.side.upper() != "SELL":
            return None

        positions = [
            p
            for p in self.db.get_open_positions()
            if p["wallet_label"] == wallet_label and p["asset_id"] == sell_trade.asset_id
        ]
        if not positions:
            return None

        position = positions[0]
        resolved_exit = exit_price if exit_price is not None else fetch_midpoint_price(sell_trade.asset_id)
        if resolved_exit is None:
            return None

        closed = self.db.close_paper_position(
            position_id=position["id"],
            exit_price=resolved_exit,
            closed_at=sell_trade.timestamp or time.time(),
        )
        if closed:
            self.db.add_log(
                "COPY",
                f"PAPER CLOSE {wallet_label} {sell_trade.asset_id[:12]} pnl={closed['pnl']:.2f}",
            )
        return closed
