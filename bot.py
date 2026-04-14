from __future__ import annotations

import argparse
import asyncio
import contextlib
import threading
import time

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Header, RichLog, Static

from copier.config import Config, WalletConfig, load_config
from copier.db import DB
from copier.executor import execute_trade
from copier.paper import PaperEngine
from copier.tracker import fetch_new_trades


def runtime_mode(db: DB, config: Config) -> str:
    mode = db.get_setting("mode")
    if mode in {"paper", "live"}:
        return mode
    return "paper" if config.settings.dry_run else "live"


def runtime_poll_interval(db: DB, config: Config) -> int:
    value = db.get_setting("poll_interval")
    if value is None:
        return config.settings.poll_interval_seconds
    try:
        return max(1, int(value))
    except ValueError:
        return config.settings.poll_interval_seconds


def sync_wallets_from_config(db: DB, config: Config) -> None:
    for wallet in config.wallets:
        db.add_wallet(wallet.address, wallet.label, wallet.copy_ratio)


def poll_once(db: DB, config: Config, paper: PaperEngine) -> None:
    mode = runtime_mode(db, config)
    config.settings.dry_run = mode == "paper"
    wallets = db.get_wallets(active_only=True)

    for row in wallets:
        address = row["address"]
        wallet_cfg = WalletConfig(
            address=address,
            label=row["label"],
            copy_ratio=float(row["copy_ratio"]),
        )
        since = db.get_last_seen(address)
        trades = fetch_new_trades(address, since_timestamp=since, api_key=config.api_key)
        if not trades:
            continue

        for trade in reversed(trades):
            inserted = db.insert_observed_trade(
                {
                    "id": trade.id,
                    "wallet": trade.wallet,
                    "timestamp": trade.timestamp,
                    "asset_id": trade.asset_id,
                    "condition_id": trade.condition_id,
                    "side": trade.side,
                    "price": trade.price,
                    "size_usdc": trade.size_usdc,
                    "size_shares": trade.size_shares,
                    "outcome": trade.outcome,
                }
            )
            if not inserted:
                db.update_last_seen(address, trade.timestamp)
                continue

            if trade.side not in config.settings.copy_sides:
                db.add_log("SKIP", f"{wallet_cfg.label} side filtered: {trade.side}")
                db.update_last_seen(address, trade.timestamp)
                continue

            execute_trade(trade, wallet_cfg, config, paper=paper)
            db.mark_observed_copied(trade.id)
            db.update_last_seen(address, trade.timestamp)

    db.add_log("POLL", f"Polled {len(wallets)} wallet(s) in {mode} mode")


class CopierTUI(App):
    BINDINGS = [("q", "quit", "Quit"), ("p", "toggle_mode", "Toggle Paper/Live")]

    def __init__(self, db: DB, config: Config) -> None:
        super().__init__()
        self.db = db
        self.config = config
        self.sidebar: Static | None = None
        self.log_widget: RichLog | None = None
        self._last_log_id = 0
        self._last_poll_at = 0.0
        self._poll_task: asyncio.Task | None = None
        self._stop_event = threading.Event()
        self.paper = PaperEngine(db)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal():
            with Vertical(id="sidebar"):
                self.sidebar = Static(id="stats")
                yield self.sidebar
            self.log_widget = RichLog(highlight=False, wrap=True, id="logs")
            yield self.log_widget
        yield Footer()

    async def on_mount(self) -> None:
        sync_wallets_from_config(self.db, self.config)
        self.set_interval(2.0, self.refresh_ui)
        self._poll_task = asyncio.create_task(self.poll_loop())
        self.refresh_ui()

    async def on_unmount(self) -> None:
        self._stop_event.set()
        if self._poll_task:
            self._poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._poll_task
        self.db.close()

    async def poll_loop(self) -> None:
        backoff = 1.0
        while not self._stop_event.is_set():
            try:
                poll_once(self.db, self.config, self.paper)
                self._last_poll_at = time.time()
                backoff = 1.0
            except Exception as exc:  # pragma: no cover - defensive runtime loop
                self.db.add_log("ERROR", f"Poll failure: {exc}")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
                continue
            await asyncio.sleep(runtime_poll_interval(self.db, self.config))

    def refresh_ui(self) -> None:
        stats = self.db.get_stats()
        mode = runtime_mode(self.db, self.config).upper()
        sidebar_lines = [
            f"[{mode}]",
            f"PnL: {stats['pnl']:.2f} USDC",
            f"Win rate: {stats['win_rate'] * 100:.1f}%",
            f"Trades: {stats['trade_count']}",
            f"Positions: {stats['positions_count']}",
            f"Wallets: {stats['wallets_count']}",
            f"Last poll: {time.strftime('%H:%M:%S', time.localtime(self._last_poll_at)) if self._last_poll_at else '-'}",
        ]
        if self.sidebar:
            self.sidebar.update("\n".join(sidebar_lines))

        if self.log_widget:
            new_logs = self.db.get_logs(since_id=self._last_log_id, limit=200)
            for row in new_logs:
                level = row["level"].upper()
                tag = {
                    "COPY": "[green][COPY][/green]",
                    "SKIP": "[yellow][SKIP][/yellow]",
                    "ERROR": "[red][ERR][/red]",
                    "POLL": "[dim][POLL][/dim]",
                }.get(level, f"[{level}]")
                self.log_widget.write(f"{tag} {row['message']}")
                self._last_log_id = row["id"]

    def action_toggle_mode(self) -> None:
        current = runtime_mode(self.db, self.config)
        new_mode = "live" if current == "paper" else "paper"
        self.db.set_setting("mode", new_mode)
        self.db.add_log("INFO", f"Mode changed to {new_mode}")
        self.refresh_ui()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()

    config = load_config(args.config)
    db = DB(config.settings.db_path)
    app = CopierTUI(db=db, config=config)
    app.run()


if __name__ == "__main__":
    main()
