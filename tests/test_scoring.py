"""Unit tests: scoring, history, RSS parsing, budget guard. Run: python3 -m pytest -q
(or python3 tests/test_scoring.py without pytest)."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dealfinder import history, rss_feeds, scoring, serpapi_verify  # noqa: E402


def fare(**kw):
    f = {"source": "Travelpayouts", "origin": "MSP", "origin_group": "MSP", "dest": "NRT",
         "dest_city": "TYO", "trip": "RT", "price": 500, "depart": "2027-03-01",
         "return": "2027-03-10", "stops": 1}
    f.update(kw)
    return f


def test_pct_below_and_labels():
    f = scoring.score(fare(price=650), 1000, "x", 10)
    assert f["pct_below"] == 0.35 and f["label"] == "deal"
    f = scoring.score(fare(price=350), 1000, "x", 10)
    assert f["label"] == "mistake"
    f = scoring.score(fare(price=900), 1000, "x", 10)
    assert f["label"] == "fare"


def test_no_claim_without_enough_points():
    f = scoring.score(fare(price=100), 1000, "x", 2)
    assert f["pct_below"] is None and f["label"] == "fare"


def test_per_1000mi_round_trip_doubles_distance():
    f = scoring.score(fare(price=600), None, "x", 0)
    # MSP–NRT ≈ 6,000 mi each way → 12,000 flown → ~$50 per 1,000 mi
    assert 45 <= f["per_1000mi"] <= 55, f["per_1000mi"]
    assert f["nights"] == 9


def test_baseline_priority():
    verified = fare(verified=True, typical_range=[800, 1200])
    b, src, _ = scoring.pick_baseline(verified, (700.0, 10), [600, 650, 700])
    assert b == 1000 and "Google" in src
    b, src, _ = scoring.pick_baseline(fare(), (700.0, 10), [600, 650, 700])
    assert b == 700 and "history" in src
    b, src, _ = scoring.pick_baseline(fare(), (None, 0), [600, 650, 700])
    assert b == 650 and "monthly" in src
    b, src, _ = scoring.pick_baseline(fare(), (None, 0), [600])
    assert b is None


def test_history_record_and_baseline():
    h = {}
    history.record(h, [fare(price=500), fare(price=700), fare(price=900)], "2026-11-01")
    history.record(h, [fare(price=800)], "2026-11-02")
    k = "MSP-TYO-RT"
    assert h[k]["2026-11-01"] == {"min": 500, "p50": 700, "n": 3}
    b, n = history.baseline(h, k, today="2026-11-03")
    assert n == 2 and b == 750
    # today's own data is excluded
    b, n = history.baseline(h, k, today="2026-11-02")
    assert n == 1 and b == 700


def test_rss_parse_flight_deal_headline():
    d = rss_feeds.parse_item("The Flight Deal", "Delta: Minneapolis – Dublin, Ireland. $505 (Basic Economy) / "
                             "$745 (Regular Economy). Roundtrip, including all Taxes", "https://x", "", 0)
    assert d and d["origin"] == "MSP" and d["dest"] == "DUB" and d["price"] == 505 and d["trip"] == "RT"
    # Minnesota departures only: Chicago / "multiple US cities" deals are dropped
    assert rss_feeds.parse_item("The Flight Deal", "United: Chicago – Dublin, Ireland. $505 ...", "u", "", 0) is None
    assert rss_feeds.parse_item("Thrifty Traveler", "Fly to Tokyo from Multiple US Cities for $499", "u", "", 0) is None
    assert rss_feeds.parse_item("The Flight Deal", "Delta: Seattle – Porto, Portugal. $567 ...", "u", "", 0) is None


def test_budget_guard_hard_limits():
    with tempfile.TemporaryDirectory() as d:
        serpapi_verify.BUDGET_FILE = Path(d) / "b.json"
        g = serpapi_verify.BudgetGuard(soft_cap=230, per_day=7)
        g.account_left = None
        assert g.remaining() == 0  # can't confirm with SerpApi → nothing
        g.account_left = 15
        assert g.remaining() == 5  # 15 - safety margin 10
        g.account_left = 250
        g.state["used"] = 229
        assert g.remaining() == 1  # monthly soft cap
        g.state["used"] = 0
        for _ in range(7):
            g.record()
        assert g.remaining() == 0  # daily cap


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
