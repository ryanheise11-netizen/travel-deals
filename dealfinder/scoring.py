"""Deal scoring: how far below normal is this fare, and is it worth flying?

baseline (typical price), in priority order:
  1. Google's typical_price_range midpoint, for SerpApi-verified fares (same price source)
  2. our own route history: median of daily medians, needs >= 5 days
  3. Travelpayouts monthly minimums for the route (bootstrap; conservative, since
     they're the cheapest fare each month, so % below is understated, not inflated)
  A % below claim needs >= MIN_BASELINE_POINTS data points, else it's "not enough history".
"""
from __future__ import annotations

import datetime as dt
import statistics

from . import geo
from .config import DEAL_THRESHOLD, MIN_BASELINE_POINTS, MISTAKE_THRESHOLD

HISTORY_MIN_DAYS = 5


def nights(f: dict) -> int | None:
    if f.get("trip") != "RT" or not f.get("depart") or not f.get("return"):
        return None
    return (dt.date.fromisoformat(f["return"]) - dt.date.fromisoformat(f["depart"])).days


def pick_baseline(f: dict, hist_base: tuple[float | None, int],
                  monthly_mins: list[float] | None) -> tuple[float | None, str, int]:
    tr = f.get("typical_range")
    if f.get("verified") and tr and len(tr) == 2 and tr[0] and tr[1]:
        return (tr[0] + tr[1]) / 2, "Google typical range", 2 + MIN_BASELINE_POINTS
    hb, n = hist_base
    if hb and n >= HISTORY_MIN_DAYS:
        return hb, f"{n}-day price history", n
    if monthly_mins and len(monthly_mins) >= MIN_BASELINE_POINTS:
        return float(statistics.median(monthly_mins)), "monthly lows (bootstrap)", len(monthly_mins)
    if hb and n >= 1 and monthly_mins:
        merged = monthly_mins + [hb] * n
        if len(merged) >= MIN_BASELINE_POINTS:
            return float(statistics.median(merged)), "early history + monthly lows", len(merged)
    return None, "not enough history", (n or 0) + len(monthly_mins or [])


def score(f: dict, baseline: float | None, baseline_src: str, points: int) -> dict:
    """Mutates and returns f with scoring fields."""
    o = geo.coords(f["origin"]) and f["origin"]
    miles = geo.distance_miles(f["origin"], f["dest"]) if f.get("dest") and o else None
    flown = (miles * (2 if f["trip"] == "RT" else 1)) if miles else None
    f["miles"] = round(miles) if miles else None
    f["per_1000mi"] = round(f["price"] / flown * 1000) if flown and flown > 50 else None
    f["nights"] = nights(f)
    f["baseline"] = round(baseline) if baseline else None
    f["baseline_source"] = baseline_src
    f["baseline_points"] = points

    pct = None
    if baseline and points >= MIN_BASELINE_POINTS:
        pct = 1 - f["price"] / baseline
    f["pct_below"] = round(pct, 3) if pct is not None else None

    # A "possible mistake fare" needs a solid baseline (our own history or Google's
    # typical range). Bootstrap baselines are too noisy to make that claim.
    solid = "bootstrap" not in baseline_src and "early" not in baseline_src
    if pct is not None and pct >= MISTAKE_THRESHOLD and solid:
        f["label"] = "mistake"
    elif pct is not None and pct >= DEAL_THRESHOLD:
        f["label"] = "deal"
    else:
        f["label"] = "fare"

    # --- ranking score ---
    s = (pct or 0) * 100
    stops = f.get("stops")
    if stops == 0:
        s += 8
    elif stops is not None and stops >= 2:
        s -= 4 * (stops - 1)
    if f.get("per_1000mi") is not None:
        if f["per_1000mi"] <= 40:
            s += 10
        elif f["per_1000mi"] <= 60:
            s += 5
    n = f["nights"]
    if n is not None and n < 2:
        s -= 15  # day trips / 1-nighters are rarely what you want
    if f.get("verify_failed"):
        s -= 20
    if f.get("verified"):
        s += 3  # a confirmed fare beats a cached one of equal merit
    if f.get("miles"):
        s += min(10, f["miles"] / 500)  # favor real trips: long-haul gets up to +10
    if f.get("origin_kind") == "drive":
        s -= 10  # ORD/DSM need to clear a higher bar than MSP
    f["score"] = round(s, 1)
    return f
