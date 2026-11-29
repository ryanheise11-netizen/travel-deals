"""Minimal stdlib HTTP helpers (no third-party deps → nothing to install in CI)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import USER_AGENT


class HttpError(Exception):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} for {redact(url)}: {body[:200]}")
        self.status = status
        self.body = body


def redact(url: str) -> str:
    """Strip secrets from URLs before they ever reach a log."""
    parts = urllib.parse.urlsplit(url)
    q = [(k, "***" if k in ("api_key", "token", "client_id") else v)
         for k, v in urllib.parse.parse_qsl(parts.query)]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q)))


def get(url: str, params: dict | None = None, headers: dict | None = None,
        timeout: int = 30, retries: int = 2) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    h = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    h.update(headers or {})
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            last = HttpError(e.code, body, url)
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            raise last
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
    raise last  # type: ignore[misc]


def get_json(url: str, params: dict | None = None, headers: dict | None = None, **kw):
    return json.loads(get(url, params, headers, **kw).decode("utf-8"))
