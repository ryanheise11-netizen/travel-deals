"""Phase 5: email alerts for standout deals, for free.

How: open a GitHub Issue in this repo. GitHub emails the repo owner about new
issues (Settings → Notifications → "Watching" + email), so no mail server,
no extra account and no extra secret are needed. The workflow's built-in
GITHUB_TOKEN is enough (permissions: issues: write).

Each deal alerts at most once (data/alerts_sent.json, 30-day memory).
"""
from __future__ import annotations

import json
import os
import time
import urllib.request

from .config import ALERT_SCORE, DATA_DIR

SENT_FILE = DATA_DIR / "alerts_sent.json"


def should_alert(d: dict, threshold: float = ALERT_SCORE) -> bool:
    if d.get("source") != "Travelpayouts":
        return False
    if d.get("label") == "mistake":
        return True
    return d.get("score", 0) >= threshold and d.get("label") == "deal"


def alert_key(d: dict) -> str:
    return f"{d['origin']}-{d.get('dest')}-{d['trip']}-{d.get('depart')}-{d.get('return', '')}"


def body(d: dict, site_url: str) -> str:
    pct = f"{round(d['pct_below'] * 100)}% below normal" if d.get("pct_below") is not None else ""
    dates = f"{d.get('depart')} → {d.get('return')} ({d.get('nights')} nights)" if d["trip"] == "RT" else f"one way {d.get('depart')}"
    lines = [
        f"## {d['city']}, {d.get('country', '')} for ${d['price']} per person",
        "",
        f"- **Route:** {d['origin']} → {d.get('dest')} · {'round trip' if d['trip'] == 'RT' else 'one way'}",
        f"- **Dates:** {dates}",
        f"- **Airline / stops:** {d.get('airline_name', '?')} · {d.get('stops', '?')} stop(s)",
        f"- **Deal:** {pct} (usually ~${d.get('baseline')} · {d.get('baseline_source')})",
        f"- **Price per 1,000 mi:** ${d.get('per_1000mi')}",
        f"- **Price check:** {'✓ live Google Flights price' if d.get('verified') else 'cached price, may have changed'}",
        "",
        f"**[Book / check price ↗]({d['link']})**  ·  [Open the deals site]({site_url})",
        "",
        "_Mistake fares often vanish within hours and are sometimes cancelled. Don't book "
        "non-refundable extras until the ticket is ticketed._" if d.get("label") == "mistake" else "",
        "",
        "<sub>Automated alert from the deal finder. Close this issue when you've seen it.</sub>",
    ]
    return "\n".join(lines)


def _gh(method: str, path: str, payload: dict | None = None) -> dict:
    repo = os.environ["GITHUB_REPOSITORY"]
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}{path}", method=method,
        data=json.dumps(payload).encode() if payload else None,
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                 "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "msp-deal-finder"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def send(deals: list[dict], threshold: float = ALERT_SCORE, max_alerts: int = 3, log=print) -> int:
    if not (os.environ.get("GITHUB_TOKEN") and os.environ.get("GITHUB_REPOSITORY")):
        log("  Alerts: not running in GitHub Actions — skipped")
        return 0
    sent = json.loads(SENT_FILE.read_text()) if SENT_FILE.exists() else {}
    cutoff = time.time() - 30 * 86400
    sent = {k: v for k, v in sent.items() if v > cutoff}
    owner, name = os.environ["GITHUB_REPOSITORY"].split("/")
    site_url = f"https://{owner.lower()}.github.io/{name}/"
    n = 0
    for d in sorted(deals, key=lambda d: -d.get("score", 0)):
        if n >= max_alerts:
            break
        if not should_alert(d, threshold) or alert_key(d) in sent:
            continue
        tag = "⚡ Mistake fare" if d.get("label") == "mistake" else "🔥 Deal"
        title = f"{tag}: {d['origin']} → {d['city']} ${d['price']} ({d.get('depart')})"
        try:
            _gh("POST", "/issues", {"title": title, "body": body(d, site_url), "labels": ["deal-alert"]})
            sent[alert_key(d)] = time.time()
            n += 1
            log(f"  Alert sent: {title}")
        except Exception as e:
            log(f"  ! Alert failed: {e}")
    SENT_FILE.write_text(json.dumps(sent, indent=1))
    if not n:
        log("  Alerts: nothing new above the threshold")
    return n
