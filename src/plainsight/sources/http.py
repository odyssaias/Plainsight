"""Polite HTTP with an on-disk cache so repeat checks are fast and don't hammer anyone."""
from __future__ import annotations

import hashlib
import json
import time

import httpx
import trafilatura
from bs4 import BeautifulSoup

from .. import __version__
from ..config import CACHE_DIR

UA = (f"Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0 plainsight/{__version__}")
API_UA = f"plainsight/{__version__} (open-source values checker; +https://github.com/odyssaias/Plainsight)"
TTL = 7 * 24 * 3600
_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
                               follow_redirects=True, timeout=20.0)
    return _client


def _cache_path(kind: str, key: str):
    return CACHE_DIR / kind / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")


def cache_get(kind: str, key: str, ttl: int = TTL):
    p = _cache_path(kind, key)
    try:
        if p.exists() and time.time() - p.stat().st_mtime < ttl:
            return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        pass
    return None


def cache_put(kind: str, key: str, value) -> None:
    p = _cache_path(kind, key)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value))
    except OSError:
        pass


def get_json(url: str, params: dict | None = None, headers: dict | None = None, timeout: float | None = None):
    key = url + json.dumps(params or {}, sort_keys=True)
    hit = cache_get("json", key)
    if hit is not None:
        return hit
    r = client().get(url, params=params, headers={"User-Agent": API_UA, **(headers or {})}, **({"timeout": timeout} if timeout else {}))
    r.raise_for_status()
    data = r.json()
    cache_put("json", key, data)
    return data


def html_to_text(html: str, url: str = "") -> str:
    text = trafilatura.extract(html, url=url or None, include_comments=False, include_tables=True,
                               favor_recall=True, output_format="txt") or ""
    if len(text) < 800:
        soup = BeautifulSoup(html, "html.parser")
        for t in soup(["script", "style", "noscript", "nav", "header", "footer", "svg", "form"]):
            t.decompose()
        alt = soup.get_text("\n")
        text = alt if len(alt) > len(text) else text
    import re
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def fetch_page(url: str, max_chars: int = 60000) -> tuple[str, str] | None:
    """-> (title, text) or None. Cached."""
    hit = cache_get("page", url)
    if hit is not None:
        return (hit["title"], hit["text"]) if hit else None
    try:
        r = client().get(url)
    except httpx.HTTPError:
        return None
    ct = r.headers.get("content-type", "")
    if r.status_code != 200 or ("html" not in ct and "text" not in ct):
        cache_put("page", url, {})
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    title = (soup.title.get_text(" ", strip=True) if soup.title else "")[:200]
    text = html_to_text(r.text, str(r.url))[:max_chars]
    if len(text) < 300:
        cache_put("page", url, {})
        return None
    cache_put("page", url, {"title": title, "text": text})
    return title, text
