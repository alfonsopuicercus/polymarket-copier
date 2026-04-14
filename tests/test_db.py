import time


def test_schema_creates_all_tables(tmp_db):
    tables = {
        row[0]
        for row in tmp_db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {
        "wallets",
        "observed_trades",
        "paper_positions",
        "paper_trades",
        "log_entries",
        "scout_results",
        "settings",
    } <= tables


def test_add_and_get_wallet(tmp_db):
    tmp_db.add_wallet("0xABC", "whale_1", 0.5)
    wallets = tmp_db.get_wallets()
    assert len(wallets) == 1
    assert wallets[0]["address"] == "0xabc"
    assert wallets[0]["label"] == "whale_1"
    assert wallets[0]["copy_ratio"] == 0.5
    assert wallets[0]["active"] == 1


def test_last_seen_starts_none(tmp_db):
    tmp_db.add_wallet("0xABC", "w", 1.0)
    assert tmp_db.get_last_seen("0xABC") is None


def test_update_last_seen(tmp_db):
    tmp_db.add_wallet("0xABC", "w", 1.0)
    ts = time.time()
    tmp_db.update_last_seen("0xABC", ts)
    assert abs(tmp_db.get_last_seen("0xABC") - ts) < 0.001


def test_insert_observed_trade_deduplication(tmp_db):
    trade = dict(
        id="tx-1",
        wallet="0xabc",
        timestamp=1.0,
        asset_id="a1",
        condition_id="c1",
        side="BUY",
        price=0.6,
        size_usdc=50.0,
        size_shares=83.3,
        outcome="Yes",
    )
    assert tmp_db.insert_observed_trade(trade) is True
    assert tmp_db.insert_observed_trade(trade) is False


def test_settings_get_set(tmp_db):
    assert tmp_db.get_setting("mode", "paper") == "paper"
    tmp_db.set_setting("mode", "live")
    assert tmp_db.get_setting("mode", "paper") == "live"


def test_add_log_and_get_logs(tmp_db):
    tmp_db.add_log("INFO", "hello world")
    logs = tmp_db.get_logs(since_id=0, limit=10)
    assert len(logs) == 1
    assert logs[0]["message"] == "hello world"
    assert logs[0]["level"] == "INFO"


def test_get_logs_since_id(tmp_db):
    tmp_db.add_log("INFO", "first")
    tmp_db.add_log("INFO", "second")
    logs = tmp_db.get_logs(since_id=0, limit=10)
    first_id = logs[0]["id"]
    later = tmp_db.get_logs(since_id=first_id, limit=10)
    assert len(later) == 1
    assert later[0]["message"] == "second"
