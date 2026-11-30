"""Pipeline entry point.

  python3 -m dealfinder.run --fetch-only     # phase 1: fetch + print
  python3 -m dealfinder.run                  # full pipeline
  python3 -m dealfinder.run --no-verify      # skip SerpApi (saves budget)
"""
from __future__ import annotations

import argparse
import sys

from . import geo, rss_feeds, serpapi_verify, travelpayouts
from .config import SERPAPI_KEY, TRAVELPAYOUTS_TOKEN


def table(fares: list[dict], n: int = 15) -> str:
    rows = []
    for f in fares[:n]:
        info = geo.city_info(f["dest"]) if f.get("dest") else None
        dest = f"{info['name']}, {info['country']}" if info else (f.get("dest_text") or f.get("dest") or "?")
        stops = "?" if f.get("stops") is None else ("nonstop" if f["stops"] == 0 else f"{f['stops']} stop")
        rows.append(f"  {f['origin']:>4} → {f.get('dest') or '???':<4} {dest[:28]:<28} "
                    f"${f['price']:>5} {f['trip']}  {f.get('depart') or '':<10} {f.get('return') or '':<10} "
                    f"{(f.get('airline') or f.get('airline_name') or '')[:12]:<12} {stops:<8} "
                    f"{'✓live' if f.get('verified') else f['source']}")
    return "\n".join(rows)


def fetch_phase(args, log=print) -> tuple[list[dict], list[dict]]:
    log("== Reference data")
    p = geo.places()
    log(f"  {len(p['airports'])} airports, {len(p['cities'])} cities cached")

    tp: list[dict] = []
    if TRAVELPAYOUTS_TOKEN:
        log("== Travelpayouts sweep")
        origins = args.origins.split(",") if args.origins else None
        months = travelpayouts.months()[: args.months] if args.months else None
        tp = travelpayouts.sweep(origins, months, log=log)
    else:
        log("== Travelpayouts: TRAVELPAYOUTS_TOKEN not set — skipped")

    log("== RSS feeds")
    rss = rss_feeds.fetch(log=log)
    return tp, rss


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--verify-max", type=int, default=None, help="cap SerpApi searches this run")
    ap.add_argument("--origins", default="", help="comma list, e.g. MSP,RST (testing)")
    ap.add_argument("--months", type=int, default=0, help="limit months swept (testing)")
    ap.add_argument("--hotels-max", type=int, default=None, help="cap hotel searches this run")
    ap.add_argument("--no-found-at", action="store_true", help="skip the found_at lookup (testing)")
    ap.add_argument("--alert-score", type=float, default=None, help="override alert threshold (testing)")
    args = ap.parse_args(argv)

    tp, rss = fetch_phase(args)

    if args.fetch_only:
        tp.sort(key=lambda f: f["price"])
        by_origin: dict[str, list] = {}
        for f in tp:
            by_origin.setdefault(f["origin_group"], []).append(f)
        print(f"\n== {len(tp)} Travelpayouts fares")
        for o, fs in by_origin.items():
            dests = len({f['dest_city'] for f in fs})
            print(f"\n-- {o}: {len(fs)} fares to {dests} destinations; cheapest international:")
            intl = [f for f in fs if (geo.city_info(f['dest']) or {}).get('region') not in ('USA & Canada', None)]
            print(table(intl, 8))
        print(f"\n== {len(rss)} RSS deals leaving from Minnesota")
        print(table(sorted(rss, key=lambda f: f["price"]), 20))

        if SERPAPI_KEY and not args.no_verify and tp:
            n = args.verify_max if args.verify_max is not None else 2
            guard = serpapi_verify.BudgetGuard(per_day=n)
            intl = [f for f in tp if f["trip"] == "RT" and f["origin"] == "MSP"
                    and (geo.city_info(f['dest']) or {}).get('region') not in ('USA & Canada', None)]
            sample = intl[:n]
            print(f"\n== SerpApi live check of {len(sample)} fare(s) (budget-guarded)")
            serpapi_verify.verify(sample, guard)
            print(table(sample))
        return 0

    from . import pipeline  # phases 2+ (scoring, photos, site data, alerts)
    return pipeline.run(tp, rss, args)


if __name__ == "__main__":
    sys.exit(main())
