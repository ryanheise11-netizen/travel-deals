"""When each cached price was found (data/seen.json), committed back to the repo by CI.

Shape: {"MSP|LON|RT|2027-01-10|2027-01-17": {"first": 1764400000, "last": 1764570000, "price": 612}, ...}
"first" resets whenever the price changes, so it means "this price has been around since".
The fare API's own found_at time is preferred when it has one (see travelpayouts.found_at_index).
"""
from __future__ import annotations

import json
import time

from .config import DATA_DIR, SEEN_KEEP_DAYS

SEEN_FILE = DATA_DIR / "seen.json"


def key(f: dict) -> str:
    return "|".join([f["origin"], f.get("dest_city") or "?", f["trip"], f.get("depart") or "", f.get("return") or ""])


def load() -> dict:
    if SEEN_FILE.exists():
        return json.loads(SEEN_FILE.read_text())
    return {}


def record(seen: dict, fares: list[dict], now: int | None = None) -> None:
    """Update first/last seen for this run's cached fares (cheapest price per key)."""
    now = int(now or time.time())
    best: dict[str, int] = {}
    for f in fares:
        if f.get("source") != "Travelpayouts" or not f.get("dest_city"):
            continue
        k = key(f)
        p = round(f.get("cached_price", f["price"]))
        if k not in best or p < best[k]:
            best[k] = p
    for k, p in best.items():
        e = seen.get(k)
        if e and e["price"] == p:
            e["last"] = now
        else:
            seen[k] = {"first": now, "last": now, "price": p}


def save(seen: dict, now: int | None = None) -> None:
    cutoff = int(now or time.time()) - SEEN_KEEP_DAYS * 86400
    kept = {k: v for k, v in seen.items() if v["last"] >= cutoff}
    SEEN_FILE.write_text(json.dumps(kept, separators=(",", ":"), sort_keys=True))


def stamp(fares: list[dict], seen: dict, found: dict, now: int | None = None) -> None:
    """Set f["price_seen"] (epoch seconds): the fare API's found_at if known, else when we
    first saw this price (now, for a price we haven't seen before)."""
    now = int(now or time.time())
    for f in fares:
        if f.get("source") != "Travelpayouts":
            continue
        k = key(f)
        p = round(f.get("cached_price", f["price"]))
        t = found.get(k)
        if t and t <= now:
            f["price_seen"] = int(t)
            f["price_seen_src"] = "found"
            continue
        e = seen.get(k)
        f["price_seen"] = e["first"] if e and e["price"] == p else now
        f["price_seen_src"] = "first_seen"
