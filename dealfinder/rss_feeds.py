"""Deal-site RSS feeds → normalized deals departing our airports or nearby hubs.

Only public RSS feeds are read (no page scraping). Headlines are parsed with
regexes, so oddly-worded posts are skipped rather than guessed at.
"""
from __future__ import annotations

import email.utils
import html
import re
import time
import xml.etree.ElementTree as ET

from . import geo, http
from .config import RSS_FEEDS, RSS_NEARBY_KEYWORDS, RSS_ORIGIN_KEYWORDS

MAX_AGE_DAYS = 14

PRICE_RE = re.compile(r"\$\s?(\d{1,2},?\d{3}|\d{2,4})(?!\d)")
# The Flight Deal: "Airline: Origin – Destination, Country. $532 (Basic Economy) / ... Roundtrip, ..."
TFD_RE = re.compile(r"^(?P<airline>[^:]+):\s*(?P<origin>.+?)\s+[–\-—]\s+(?P<dest>.+?)\.\s+\$")
# Generic: "... from Minneapolis to Tokyo, Japan for $499 ..."
GENERIC_RE = re.compile(r"\bfrom\s+(?P<origin>[A-Z][\w .'’,/&-]+?)\s+to\s+(?P<dest>[A-Z][\w .'’,-]+?)(?:\s+(?:for|from|starting|–|-)\b|[.!(]|$)")


def _text(el, tag: str) -> str:
    return (el.findtext(tag) or "").strip()


def match_origin(text: str) -> tuple[str | None, bool]:
    """Returns (origin airport code or None, is_nearby_hub)."""
    low = f" {text.lower()} "
    for code, words in RSS_ORIGIN_KEYWORDS.items():
        for w in words:
            if len(w) <= 3:
                if re.search(rf"\b{re.escape(w)}\b", low) and w.upper() == code:
                    return code, False
            elif w in low:
                return code, False
    for w in RSS_NEARBY_KEYWORDS:
        if re.search(rf"\b{re.escape(w)}\b", low):
            return None, True
    return None, False


def _city_index() -> dict:
    p = geo.places()
    idx: dict[str, list] = {}
    for code, (name, country, lat, lon, tz) in p["cities"].items():
        idx.setdefault(name.lower(), []).append((code, country))
    return idx


_IDX: dict | None = None


def lookup_city(name: str) -> str | None:
    """'Porto, Portugal' → 'OPO'. Picks the match whose country name fits, if given."""
    global _IDX
    if _IDX is None:
        _IDX = _city_index()
    name = html.unescape(name).strip()
    city, _, country = name.partition(",")
    key = city.strip().lower()
    cands = _IDX.get(key, []) or _IDX.get(f"{key} city", [])
    if not cands:
        # fall back to an airport whose name starts with the city ("Cebu" → Mactan-Cebu? no; "Cebu ..." yes)
        for code, a in geo.places()["airports"].items():
            if a[0].lower().startswith(key) or f"-{key}" in a[0].lower():
                return a[1] or code
        return None
    if country.strip() and len(cands) > 1:
        countries = geo.places()["countries"]
        for code, cc in cands:
            if countries.get(cc, "").lower() == country.strip().lower():
                return code
    return cands[0][0]


def parse_item(feed_name: str, title: str, link: str, desc: str, pub_ts: float) -> dict | None:
    title = html.unescape(title)
    prices = [int(p.replace(",", "")) for p in PRICE_RE.findall(title)]
    if not prices:
        return None
    origin_txt = dest_txt = airline = None
    m = TFD_RE.match(title)
    if m:
        airline, origin_txt, dest_txt = m["airline"].strip(), m["origin"], m["dest"]
    else:
        g = GENERIC_RE.search(title)
        if g:
            origin_txt, dest_txt = g["origin"], g["dest"]
    probe = origin_txt or title
    origin, nearby = match_origin(probe)
    if not origin and not nearby:
        return None
    dest_city = lookup_city(dest_txt) if dest_txt else None
    low = title.lower()
    trip = "OW" if ("one way" in low or "one-way" in low) else "RT"
    return {
        "source": feed_name.split(" (")[0],
        "origin": origin or "HUB",
        "origin_group": origin or "HUB",
        "nearby_hub": bool(nearby and not origin),
        "origin_text": (origin_txt or "").strip(),
        "dest": dest_city,
        "dest_city": dest_city,
        "dest_text": (dest_txt or "").strip(),
        "trip": trip,
        "price": min(prices),
        "depart": "",
        "return": "",
        "airline": "",
        "airline_name": airline or "",
        "stops": None,
        "link": link,
        "headline": title,
        "published": int(pub_ts),
        "verified": False,
    }


def fetch(log=print) -> list[dict]:
    seen_links: set[str] = set()
    deals: list[dict] = []
    cutoff = time.time() - MAX_AGE_DAYS * 86400
    for name, url in RSS_FEEDS.items():
        try:
            raw = http.get(url, timeout=20, retries=0)
            root = ET.fromstring(raw)
        except http.HttpError as e:
            log(f"  RSS {name}: unavailable (HTTP {e.status}) — skipped")
            continue
        except Exception as e:
            log(f"  RSS {name}: unavailable ({type(e).__name__}) — skipped")
            continue
        items = list(root.iter("item"))
        kept = 0
        for it in items:
            link = _text(it, "link")
            if link in seen_links:
                continue
            seen_links.add(link)
            pub = _text(it, "pubDate")
            try:
                ts = email.utils.parsedate_to_datetime(pub).timestamp()
            except Exception:
                ts = time.time()
            if ts < cutoff:
                continue
            d = parse_item(name, _text(it, "title"), link, _text(it, "description"), ts)
            if d:
                deals.append(d)
                kept += 1
        log(f"  RSS {name}: {len(items)} items, {kept} relevant to MN/nearby hubs")
    return deals
