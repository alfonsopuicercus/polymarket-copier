from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS wallets (
    address     TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    copy_ratio  REAL NOT NULL DEFAULT 1.0,
    active      INTEGER NOT NULL DEFAULT 1,
    added_at    REAL NOT NULL,
    last_seen   REAL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS observed_trades (
    id           TEXT PRIMARY KEY,
    wallet       TEXT NOT NULL,
    timestamp    REAL NOT NULL,
    asset_id     TEXT NOT NULL,
    condition_id TEXT,
    side         TEXT NOT NULL,
    price        REAL NOT NULL,
    size_usdc    REAL NOT NULL,
    size_shares  REAL NOT NULL,
    outcome      TEXT,
    copied       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS paper_positions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    wallet_label TEXT NOT NULL,
    asset_id     TEXT NOT NULL,
    condition_id TEXT,
    side         TEXT NOT NULL,
    entry_price  REAL NOT NULL,
    shares       REAL NOT NULL,
    cost_usdc    REAL NOT NULL,
    opened_at    REAL NOT NULL
);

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

CREATE TABLE IF NOT EXISTS log_entries (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    level     TEXT NOT NULL,
    message   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scout_results (
    address     TEXT PRIMARY KEY,
    score       REAL NOT NULL,
    profit_usdc REAL NOT NULL,
    win_rate    REAL NOT NULL,
    trade_count INTEGER NOT NULL,
    last_active REAL NOT NULL,
    scanned_at  REAL NOT NULL
);
"""


class DB:
    def __init__(self, path: str = "polymarket.db") -> None:
        db_path = Path(path)
        if db_path.parent != Path("."):
            db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def add_wallet(self, address: str, label: str, copy_ratio: float) -> None:
        addr = address.lower()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO wallets(address, label, copy_ratio, active, added_at, last_seen)
                VALUES(
                    ?,
                    ?,
                    ?,
                    COALESCE((SELECT active FROM wallets WHERE address=?), 1),
                    COALESCE((SELECT added_at FROM wallets WHERE address=?), ?),
                    (SELECT last_seen FROM wallets WHERE address=?)
                )
                """,
                (addr, label, copy_ratio, addr, addr, time.time(), addr),
            )
            self._conn.commit()

    def remove_wallet(self, address: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM wallets WHERE address = ?", (address.lower(),))
            self._conn.commit()

    def get_wallets(self, active_only: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM wallets"
        params: tuple[Any, ...] = ()
        if active_only:
            query += " WHERE active = 1"
        query += " ORDER BY added_at ASC"
        rows = self._conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_wallet(self, address: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM wallets WHERE address = ?", (address.lower(),)
        ).fetchone()
        return self._row_to_dict(row)

    def get_last_seen(self, address: str) -> float | None:
        row = self._conn.execute(
            "SELECT last_seen FROM wallets WHERE address = ?", (address.lower(),)
        ).fetchone()
        if row is None:
            return None
        return row["last_seen"]

    def update_last_seen(self, address: str, timestamp: float) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE wallets
                SET last_seen = CASE
                    WHEN last_seen IS NULL OR last_seen < ? THEN ?
                    ELSE last_seen
                END
                WHERE address = ?
                """,
                (timestamp, timestamp, address.lower()),
            )
            self._conn.commit()

    def insert_observed_trade(self, trade: dict[str, Any]) -> bool:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO observed_trades(
                    id, wallet, timestamp, asset_id, condition_id, side, price, size_usdc, size_shares, outcome, copied
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trade["id"],
                    trade["wallet"].lower(),
                    trade["timestamp"],
                    trade["asset_id"],
                    trade.get("condition_id"),
                    trade["side"],
                    trade["price"],
                    trade["size_usdc"],
                    trade["size_shares"],
                    trade.get("outcome"),
                    int(bool(trade.get("copied", 0))),
                ),
            )
            self._conn.commit()
        return cur.rowcount == 1

    def mark_observed_copied(self, trade_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE observed_trades SET copied=1 WHERE id=?", (trade_id,))
            self._conn.commit()

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        return row["value"]

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self._conn.commit()

    def add_log(self, level: str, message: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO log_entries(timestamp, level, message) VALUES(?, ?, ?)",
                (time.time(), level, message),
            )
            self._conn.execute(
                """
                DELETE FROM log_entries
                WHERE id IN (
                    SELECT id FROM log_entries
                    ORDER BY id DESC
                    LIMIT -1 OFFSET 5000
                )
                """
            )
            self._conn.commit()

    def get_logs(self, since_id: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT id, timestamp, level, message
            FROM log_entries
            WHERE id > ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (since_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def open_paper_position(
        self,
        wallet_label: str,
        asset_id: str,
        condition_id: str | None,
        side: str,
        entry_price: float,
        shares: float,
        cost_usdc: float,
        opened_at: float,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO paper_positions(wallet_label, asset_id, condition_id, side, entry_price, shares, cost_usdc, opened_at)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (wallet_label, asset_id, condition_id, side, entry_price, shares, cost_usdc, opened_at),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_open_positions(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM paper_positions ORDER BY opened_at ASC").fetchall()
        return [dict(row) for row in rows]

    def close_paper_position(self, position_id: int, exit_price: float, closed_at: float) -> dict[str, Any] | None:
        with self._lock:
            position = self._conn.execute(
                "SELECT * FROM paper_positions WHERE id = ?",
                (position_id,),
            ).fetchone()
            if position is None:
                return None

            entry_price = float(position["entry_price"])
            shares = float(position["shares"])
            side = position["side"].upper()
            sign = 1.0 if side == "BUY" else -1.0
            pnl = (exit_price - entry_price) * shares * sign

            self._conn.execute(
                """
                INSERT INTO paper_trades(position_id, wallet_label, asset_id, side, entry_price, exit_price, shares, pnl, opened_at, closed_at)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    position["id"],
                    position["wallet_label"],
                    position["asset_id"],
                    position["side"],
                    entry_price,
                    exit_price,
                    shares,
                    pnl,
                    position["opened_at"],
                    closed_at,
                ),
            )
            self._conn.execute("DELETE FROM paper_positions WHERE id = ?", (position_id,))
            self._conn.commit()
            return {
                "position_id": position["id"],
                "asset_id": position["asset_id"],
                "shares": shares,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "pnl": pnl,
            }

    def get_paper_trades(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM paper_trades ORDER BY closed_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_observed_trades(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM observed_trades ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def upsert_scout_result(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO scout_results(address, score, profit_usdc, win_rate, trade_count, last_active, scanned_at)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(address) DO UPDATE SET
                    score=excluded.score,
                    profit_usdc=excluded.profit_usdc,
                    win_rate=excluded.win_rate,
                    trade_count=excluded.trade_count,
                    last_active=excluded.last_active,
                    scanned_at=excluded.scanned_at
                """,
                (
                    row["address"].lower(),
                    row["score"],
                    row["profit_usdc"],
                    row["win_rate"],
                    row["trade_count"],
                    row["last_active"],
                    row["scanned_at"],
                ),
            )
            self._conn.commit()

    def get_scout_results(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM scout_results ORDER BY score DESC, profit_usdc DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_stats(self) -> dict[str, Any]:
        row = self._conn.execute(
            """
            SELECT
                COALESCE(SUM(pnl), 0) AS total_pnl,
                COUNT(*) AS trade_count,
                COALESCE(SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END), 0) AS wins
            FROM paper_trades
            """
        ).fetchone()
        open_positions = self._conn.execute("SELECT COUNT(*) AS c FROM paper_positions").fetchone()
        wallets = self._conn.execute("SELECT COUNT(*) AS c FROM wallets WHERE active=1").fetchone()
        trade_count = int(row["trade_count"])
        win_rate = (float(row["wins"]) / trade_count) if trade_count else 0.0
        return {
            "pnl": float(row["total_pnl"]),
            "trade_count": trade_count,
            "win_rate": win_rate,
            "positions_count": int(open_positions["c"]),
            "wallets_count": int(wallets["c"]),
        }
