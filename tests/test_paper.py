import time

from copier.paper import PaperEngine
from copier.tracker import ObservedTrade


def test_compute_pnl_buy():
    pnl = PaperEngine.compute_pnl("BUY", entry_price=0.4, exit_price=0.6, shares=100)
    assert abs(pnl - 20.0) < 1e-9


def test_compute_pnl_sell():
    pnl = PaperEngine.compute_pnl("SELL", entry_price=0.7, exit_price=0.5, shares=50)
    assert abs(pnl - 10.0) < 1e-9


def test_open_and_close_position(tmp_db):
    engine = PaperEngine(tmp_db)
    trade = ObservedTrade(
        id="t1",
        wallet="0xabc",
        timestamp=time.time(),
        asset_id="asset-1",
        condition_id="cond-1",
        side="BUY",
        price=0.5,
        size_usdc=20,
        size_shares=40,
        tx_hash="0xhash",
        outcome="Yes",
    )
    engine.open_position("whale", trade, copied_size_usdc=20)
    open_positions = tmp_db.get_open_positions()
    assert len(open_positions) == 1
    assert open_positions[0]["asset_id"] == "asset-1"

    sell = ObservedTrade(
        id="t2",
        wallet="0xabc",
        timestamp=time.time(),
        asset_id="asset-1",
        condition_id="cond-1",
        side="SELL",
        price=0.6,
        size_usdc=20,
        size_shares=33.3,
        tx_hash="0xhash2",
        outcome="Yes",
    )
    closed = engine.close_matching_position("whale", sell, exit_price=0.6)
    assert closed is not None
    assert closed["asset_id"] == "asset-1"
    assert closed["pnl"] > 0
    assert tmp_db.get_open_positions() == []
