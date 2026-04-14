from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

load_dotenv()


@dataclass
class WalletConfig:
    address: str
    label: str
    copy_ratio: float


@dataclass
class Settings:
    poll_interval_seconds: int
    min_trade_usdc: float
    max_trade_usdc: float
    copy_sides: list[str]
    dry_run: bool
    db_path: str


@dataclass
class Config:
    wallets: list[WalletConfig]
    settings: Settings
    private_key: str = field(repr=False)
    api_key: str = field(repr=False, default="")


def load_config(path: str = "config.yaml") -> Config:
    raw: dict[str, Any] = yaml.safe_load(Path(path).read_text()) or {}
    wallet_rows = raw.get("wallets", [])
    settings_row = raw.get("settings", {})

    wallets = [
        WalletConfig(
            address=w["address"].lower(),
            label=w.get("label", w["address"][:8]),
            copy_ratio=float(w.get("copy_ratio", 1.0)),
        )
        for w in wallet_rows
    ]

    settings = Settings(
        poll_interval_seconds=int(settings_row.get("poll_interval_seconds", 30)),
        min_trade_usdc=float(settings_row.get("min_trade_usdc", 10.0)),
        max_trade_usdc=float(settings_row.get("max_trade_usdc", 500.0)),
        copy_sides=[side.upper() for side in settings_row.get("copy_sides", ["BUY"])],
        dry_run=bool(settings_row.get("dry_run", True)),
        db_path=settings_row.get("db_path", "polymarket.db"),
    )

    private_key = os.getenv("PRIVATE_KEY", "")
    api_key = os.getenv("POLY_API_KEY", "")

    if not settings.dry_run and not private_key:
        raise ValueError("PRIVATE_KEY must be set in .env when dry_run is false")

    return Config(
        wallets=wallets,
        settings=settings,
        private_key=private_key,
        api_key=api_key,
    )
