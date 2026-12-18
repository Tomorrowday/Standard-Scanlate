from __future__ import annotations

import httpx

from .browser import USER_AGENT

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "ja,en;q=0.8",
}


def make_client(referer: str | None = None, timeout: float = 30.0) -> httpx.Client:
    headers = dict(DEFAULT_HEADERS)
    if referer:
        headers["Referer"] = referer
    return httpx.Client(headers=headers, timeout=timeout, follow_redirects=True)
