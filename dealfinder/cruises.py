"""Royal Caribbean cruises for the site (site/data/cruises.json).

The sailings themselves are hand-checked (data/cruises.json): Royal Caribbean's search
is JavaScript-only and its terms don't invite scraping, so nothing here fetches their site.
What updates automatically on every run: the cheapest round-trip flight from MSP to each
cruise port's city by month (Travelpayouts, free), and a hotel-night estimate for the night
before sailing (our hotel rates), so each cruise shows a whole-trip price.
"""
from __future__ import annotations

import datetime as dt
import json

from . import geo, hotel_rates, photos, travelpayouts
from .config import DATA_DIR, SITE_DATA_DIR, TRAVELPAYOUTS_TOKEN

CRUISES_FILE = DATA_DIR / "cruises.json"
HOME = "MSP"


def _last_departure(s: dict) -> str:
    return s.get("date") or s.get("to") or ""


def load(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    if not CRUISES_FILE.exists():
        return {"checked": None, "sailings": []}
    raw = json.loads(CRUISES_FILE.read_text())
    keep = [s for s in raw.get("sailings", []) if _last_departure(s) >= today.isoformat()]
    return {"checked": raw.get("checked"), "sailings": keep}


def months_for(s: dict, today: dt.date) -> list[str]:
    """Departure months this sailing can leave in, from this month on."""
    start = max(s.get("date") or s.get("from"), today.isoformat())[:7]
    end = (s.get("date") or s.get("to"))[:7]
    out, y, m = [], int(start[:4]), int(start[5:7])
    while f"{y:04d}-{m:02d}" <= end and len(out) < 14:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def build(log=print, today: dt.date | None = None, fares: list[dict] | None = None) -> dict:
    today = today or dt.date.today()
    data = load(today)
    sailings = data["sailings"]
    ports = sorted({s["port_city"] for s in sailings})

    # Cheapest round trip from Minnesota to each port city, per month: this run's full
    # fare sweep (MSP, RST, DLH) plus the monthly lows API for MSP. {city: {month: {p, o}}}
    this_month = today.strftime("%Y-%m")
    flights: dict[str, dict[str, dict]] = {p: {} for p in ports}

    def offer(city: str, month: str, price: float, origin: str) -> None:
        if city in flights and month >= this_month:
            cur = flights[city].get(month)
            if not cur or price < cur["p"]:
                flights[city][month] = {"p": round(price), "o": origin}

    for f in fares or []:
        if f.get("trip") == "RT" and f.get("source") == "Travelpayouts" and f.get("depart"):
            offer(f.get("dest_city"), f["depart"][:7], f.get("cached_price", f["price"]), f["origin"])
    if TRAVELPAYOUTS_TOKEN and ports:
        mp = travelpayouts.month_prices([(HOME, p, False) for p in ports], log=log)
        for p in ports:
            for m, v in (mp.get(f"{HOME}-{p}-RT") or {}).items():
                offer(p, m, v, HOME)
    flights = {p: dict(sorted(v.items())) for p, v in flights.items()}
    rates = hotel_rates.load()
    hotels, names = {}, {}
    for p in ports:
        info = geo.city_info(p) or {}
        names[p] = info.get("name", p)
        hotels[p] = hotel_rates.nightly(rates, p, info.get("region"))

    # One photo per ship (Unsplash search for the ship's name)
    pc = photos.ensure([("SHIP:" + s["ship"], s["ship"], "", f"{s['ship']} Royal Caribbean cruise ship") for s in {x["ship"]: x for x in sailings}.values()], log=log)

    out = []
    for s in sailings:
        d = dict(s)
        d["months"] = months_for(s, today)
        d["airport_city"] = names.get(s["port_city"], s["port_city"])
        p = pc.get("SHIP:" + s["ship"])
        if p:
            d["photo"] = p
        out.append(d)
    log(f"  {len(out)} Royal Caribbean sailings, flights to {sum(1 for p in ports if flights.get(p))}/{len(ports)} ports")
    result = {"checked": data["checked"], "home": HOME, "sailings": out, "flights": flights, "hotels": hotels}
    SITE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DATA_DIR / "cruises.json").write_text(json.dumps(result, separators=(",", ":")))
    return result
