"""Per-route price history (data/history.json), committed back to the repo by CI.

Shape: {"MSP-TYO-RT": {"2026-11-29": {"min": 612, "p50": 840, "n": 14}, ...}, ...}
One entry per route per UTC day; later runs on the same day merge into it.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics

from .config import DATA_DIR, HISTORY_KEEP_DAYS, HISTORY_WINDOW_DAYS

HISTORY_FILE = DATA_DIR / "history.json"


def route_key(origin: str, dest_city: str, trip: str) -> str:
    return f"{origin}-{dest_city}-{trip}"


def load() -> dict:
    if HISTORY_FILE.exists():
        return json.loads(HISTORY_FILE.read_text())
    return {}


def save(hist: dict) -> None:
    cutoff = (dt.date.today() - dt.timedelta(days=HISTORY_KEEP_DAYS)).isoformat()
    pruned = {}
    for k, days in hist.items():
        kept = {d: v for d, v in days.items() if d >= cutoff}
        if kept:
            pruned[k] = kept
    HISTORY_FILE.write_text(json.dumps(pruned, separators=(",", ":"), sort_keys=True))


def record(hist: dict, fares: list[dict], today: str | None = None) -> None:
    """Add today's observations. Only cached-source (Travelpayouts) prices are
    recorded so the history stays one consistent price source."""
    today = today or dt.date.today().isoformat()
    groups: dict[str, list[float]] = {}
    for f in fares:
        if f.get("source") != "Travelpayouts" or not f.get("dest_city"):
            continue
        k = route_key(f["origin"], f["dest_city"], f["trip"])
        groups.setdefault(k, []).append(f.get("cached_price", f["price"]))
    for k, prices in groups.items():
        day = hist.setdefault(k, {}).get(today)
        if day:  # merge with an earlier run today
            prices = prices + [day["min"], day["p50"]]
        hist[k][today] = {"min": round(min(prices)), "p50": round(statistics.median(prices)),
                          "n": len(prices) + (day["n"] if day else 0)}


def baseline(hist: dict, key: str, today: str | None = None,
             window: int = HISTORY_WINDOW_DAYS, exclude_today: bool = True) -> tuple[float | None, int]:
    """Typical price = median of the daily medians in the window. Returns (baseline, n_days).
    Today is excluded so a fare isn't compared against itself."""
    today = today or dt.date.today().isoformat()
    start = (dt.date.fromisoformat(today) - dt.timedelta(days=window)).isoformat()
    vals = [v["p50"] for d, v in hist.get(key, {}).items()
            if d >= start and (d != today or not exclude_today)]
    if not vals:
        return None, 0
    return float(statistics.median(vals)), len(vals)
