"""Place copy orders via the Polymarket CLOB API.

Uses py-clob-client (official Polymarket Python SDK).
Docs: https://github.com/Polymarket/py-clob-client
"""

from __future__ import annotations

import logging

from copier.config import Config, WalletConfig
from copier.paper import PaperEngine
from copier.tracker import ObservedTrade

logger = logging.getLogger(__name__)


def _build_client(private_key: str):
    """Lazily import and initialise the CLOB client."""
    from py_clob_client.client import ClobClient
    return ClobClient(
        host="https://clob.polymarket.com",
        key=private_key,
        chain_id=137,  # Polygon mainnet
    )


def _compute_size(trade: ObservedTrade, wallet_cfg: WalletConfig, max_usdc: float) -> float:
    """Return the USDC size to copy, clamped to max_usdc."""
    raw = trade.size_usdc * wallet_cfg.copy_ratio
    return min(raw, max_usdc)


def execute_trade(
    trade: ObservedTrade,
    wallet_cfg: WalletConfig,
    config: Config,
    paper: PaperEngine | None = None,
) -> None:
    """Dispatch trade to paper or live execution."""
    size_usdc = _compute_size(trade, wallet_cfg, config.settings.max_trade_usdc)

    if size_usdc < config.settings.min_trade_usdc:
        logger.info(
            "[SKIP] %s trade on %s — copied size $%.2f below min $%.2f",
            trade.side,
            trade.outcome or trade.asset_id[:8],
            size_usdc,
            config.settings.min_trade_usdc,
        )
        return

    # Convert USDC to shares: shares = usdc / price
    if trade.price <= 0:
        logger.warning("Skipping trade with zero price")
        return
    size_shares = size_usdc / trade.price

    if config.settings.dry_run:
        if paper is not None:
            if trade.side == "SELL":
                closed = paper.close_matching_position(wallet_cfg.label, trade)
                if closed is None:
                    paper.open_position(wallet_cfg.label, trade, copied_size_usdc=size_usdc)
            else:
                paper.open_position(wallet_cfg.label, trade, copied_size_usdc=size_usdc)
            return
        logger.info(
            "[DRY RUN] Would %s %.2f shares of %s (%s) at %.3f (~$%.2f) — copied from %s",
            trade.side,
            size_shares,
            trade.outcome or "?",
            trade.asset_id[:12],
            trade.price,
            size_usdc,
            wallet_cfg.label,
        )
        return

    # Live execution
    try:
        from py_clob_client.clob_types import OrderArgs, OrderType
        from py_clob_client.order_builder.constants import BUY, SELL

        client = _build_client(config.private_key)
        side = BUY if trade.side == "BUY" else SELL

        order_args = OrderArgs(
            price=round(trade.price, 4),
            size=round(size_shares, 2),
            side=side,
            token_id=trade.asset_id,
        )
        signed = client.create_order(order_args)
        resp = client.post_order(signed, OrderType.GTC)

        logger.info(
            "[ORDER] %s %.2f shares of %s at %.3f (~$%.2f) — %s",
            trade.side,
            size_shares,
            trade.outcome or trade.asset_id[:12],
            trade.price,
            size_usdc,
            resp,
        )
    except Exception as e:
        logger.error("Failed to place order: %s", e)


# Backwards-compatible alias for existing imports.
copy_trade = execute_trade
