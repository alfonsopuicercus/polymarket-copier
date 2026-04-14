"""Poll the Polymarket Data API for new trades from tracked wallets.

Endpoint: https://data-api.polymarket.com/activity
Docs: https://docs.polymarket.com/developers/misc-endpoints/data-api-activity
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional
from uuid import uuid4

import httpx

DATA_API = "https://data-api.polymarket.com"
logger = logging.getLogger(__name__)


@dataclass
class ObservedTrade:
    id: str
    wallet: str
    timestamp: float        # Unix seconds
    asset_id: str           # outcome token ID (used as token_id in CLOB orders)
    condition_id: str       # market condition ID
    side: str               # "BUY" or "SELL"
    price: float            # probability (0–1)
    size_usdc: float        # USDC value of the trade
    size_shares: float      # number of shares
    tx_hash: Optional[str]
    outcome: str            # "Yes" or "No"


def _parse_trade(raw: dict, wallet: str) -> ObservedTrade:
    tx_hash = raw.get("transactionHash")
    observed_id = tx_hash or raw.get("id") or f"fallback-{wallet.lower()}-{uuid4().hex}"
    return ObservedTrade(
        id=str(observed_id),
        wallet=wallet.lower(),
        timestamp=float(raw.get("timestamp", 0)),
        asset_id=raw.get("asset_id") or raw.get("assetId", ""),
        condition_id=raw.get("conditionId", ""),
        side=(raw.get("side") or "BUY").upper(),
        price=float(raw.get("price", 0)),
        size_usdc=float(raw.get("usdcSize") or raw.get("size", 0)),
        size_shares=float(raw.get("size") or 0),
        tx_hash=raw.get("transactionHash"),
        outcome=raw.get("outcome", ""),
    )


def fetch_new_trades(
    wallet: str,
    since_timestamp: Optional[float],
    api_key: str = "",
) -> List[ObservedTrade]:
    """Return trades newer than `since_timestamp` for `wallet`, newest-first."""
    params: dict = {
        "user": wallet,
        "type": "TRADE",
        "limit": 50,
        "sortBy": "TIMESTAMP",
        "sortDirection": "DESC",
    }
    if since_timestamp is not None:
        # API accepts startTs in seconds
        params["startTs"] = int(since_timestamp)

    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        resp = httpx.get(f"{DATA_API}/activity", params=params, headers=headers, timeout=10)
        resp.raise_for_status()
        items = resp.json()
    except httpx.HTTPStatusError as e:
        logger.warning("Data API %s for wallet %s: %s", e.response.status_code, wallet[:10], e)
        return []
    except Exception as e:
        logger.warning("Error fetching trades for %s: %s", wallet[:10], e)
        return []

    trades = []
    for item in items:
        trade = _parse_trade(item, wallet)
        # Skip trades at or before last seen timestamp (double-check client-side)
        if since_timestamp is not None and trade.timestamp <= since_timestamp:
            continue
        if trade.asset_id and trade.price > 0:
            trades.append(trade)

    logger.debug("Wallet %s: %d new trades found", wallet[:10], len(trades))
    return trades
