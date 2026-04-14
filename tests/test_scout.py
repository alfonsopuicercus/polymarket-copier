from copier.scout import compute_scores, recency_score


def test_recency_score_edges():
    now = 1_000_000.0
    assert recency_score(now, now=now) == 1.0
    assert recency_score(now - 31 * 86400, now=now) == 0.0


def test_compute_scores_orders_by_score():
    now = 1_000_000.0
    rows = [
        {
            "address": "0x1",
            "profit_usdc": 1000,
            "win_rate": 0.8,
            "trade_count": 100,
            "last_active": now - 2 * 86400,
        },
        {
            "address": "0x2",
            "profit_usdc": 100,
            "win_rate": 0.4,
            "trade_count": 100,
            "last_active": now - 20 * 86400,
        },
    ]
    ranked = compute_scores(rows, now=now)
    assert len(ranked) == 2
    assert ranked[0].address == "0x1"
    assert ranked[0].score > ranked[1].score
