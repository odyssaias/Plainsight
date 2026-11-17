"""Web search backends. Default is key-less Yahoo scraping (it honors site:); Bing, Brave API and SearXNG are supported."""
from __future__ import annotations

import base64
import time
import re
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from ..config import resolve_key
from . import http
from .tiers import host_of


def _bing_url(u: str) -> str:
    q = parse_qs(urlparse(u).query).get("u", [""])[0]
    if q.startswith("a1"):
        b = q[2:]
        b += "=" * (-len(b) % 4)
        try:
            return base64.urlsafe_b64decode(b).decode()
        except Exception:
            return u
    return u


_last = 0.0


def _throttle(gap: float = 0.8):
    global _last
    wait = gap - (time.time() - _last)
    if wait > 0:
        time.sleep(wait)
    _last = time.time()


def _bing(q: str, n: int) -> list[dict]:
    _throttle()
    r = http.client().get("https://www.bing.com/search", params={"q": q, "setlang": "en", "cc": "us"})
    r.raise_for_status()
    out = []
    for li in BeautifulSoup(r.text, "html.parser").select("li.b_algo"):
        a = li.select_one("h2 a")
        if a and a.get("href"):
            p = li.select_one(".b_caption p, p")
            out.append({"url": _bing_url(a["href"]), "title": a.get_text(" ", strip=True),
                        "snippet": p.get_text(" ", strip=True) if p else ""})
    return out[:n]


def _yahoo(q: str, n: int) -> list[dict]:
    """Yahoo honors site: operators for scripted queries (Bing/DDG often don't)."""
    _throttle()
    r = http.client().get("https://search.yahoo.com/search", params={"p": q})
    r.raise_for_status()
    out = []
    for d in BeautifulSoup(r.text, "html.parser").select("div.algo"):
        a = d.select_one(".compTitle a[href]") or d.select_one("a[href*='RU=']")
        if not a:
            continue
        m = re.search(r"/RU=([^/]+)/RK=", a["href"])
        if not m:
            continue
        h = d.select_one("h3, .title")
        p = d.select_one(".compText p, p")
        out.append({"url": unquote(m.group(1)), "title": (h or a).get_text(" ", strip=True),
                    "snippet": p.get_text(" ", strip=True) if p else ""})
    return out[:n]


def _brave(q: str, n: int, key: str) -> list[dict]:
    r = httpx.get("https://api.search.brave.com/res/v1/web/search", params={"q": q, "count": n},
                  headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=20)
    r.raise_for_status()
    return [{"url": x["url"], "title": x.get("title", ""), "snippet": x.get("description", "")}
            for x in r.json().get("web", {}).get("results", [])][:n]


def _searxng(q: str, n: int, base: str) -> list[dict]:
    r = httpx.get(base.rstrip("/") + "/search", params={"q": q, "format": "json"}, timeout=20)
    r.raise_for_status()
    return [{"url": x["url"], "title": x.get("title", ""), "snippet": x.get("content", "")}
            for x in r.json().get("results", [])][:n]


def search(q: str, cfg: dict, n: int = 5, site: str = "") -> list[dict]:
    """Search; if `site` is given, only results on that domain are returned (engines mangle site: sometimes)."""
    s = cfg["sources"]
    prov = s.get("search_provider", "yahoo")
    if prov == "none":
        return []
    full = f"site:{site} {q}" if site else q
    ck = f"{prov}|{full}"
    hit = http.cache_get("search", ck, ttl=24 * 3600)
    if hit is None:
        try:
            if prov == "brave":
                key = resolve_key(s, "search_api_key")
                if not key:
                    raise RuntimeError("search_provider=brave needs search_api_key")
                hit = _brave(full, n * 2, key)
            elif prov == "searxng":
                hit = _searxng(full, n * 2, s.get("searxng_url", "http://localhost:8080"))
            elif prov == "bing":
                hit = _bing(full, n * 2)
            else:                                   # "yahoo" (default, key-less); falls back to Bing
                hit = _yahoo(full, n * 2) or _bing(full, n * 2)
        except (httpx.HTTPError, RuntimeError):
            return []
        http.cache_put("search", ck, hit)
    if site:
        hit = [x for x in hit if host_of(x["url"]) == site or host_of(x["url"]).endswith("." + site)]
    return hit[:n]
