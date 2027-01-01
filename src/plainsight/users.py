"""Per-person values profiles: one profile and one history per person who shares this install.

The owner keeps the original paths (`profile.toml` and `history/`), so an existing install
keeps working untouched; anybody else gets `users/<slug>/profile.toml` and `history/<slug>/`.
`config.toml` — the AI, the sources, the API keys — stays shared: a household does not want
three copies of a key, and a guest must not be able to point the app at another model.

Which person a request belongs to, in order:

1. the `ps_user` cookie, but only when it names the person already detected or the request
   comes from one of the owner's own devices — otherwise any guest could read the owner's
   profile (and history) by setting a cookie;
2. the device it came from: `X-Forwarded-For` (Tailscale Serve sets it) -> `tailscale status
   --json` -> the tailnet login/peer that owns that address -> that person's `devices` list;
3. the owner.

`devices` entries may be a tailnet login (`sam@example.com`), a peer hostname
(`pixel-10a-1`) or a tailnet address (`100.101.102.103`); any of the three matches.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import tomllib
from http.cookies import SimpleCookie
from pathlib import Path

import tomli_w

from . import config

DEFAULT = "me"                      # the owner: profile.toml + history/ at the top level
COOKIE = "ps_user"
_TAILNET_TTL = 60.0                 # addresses and logins move; do not cache longer
_tailnet_cache: tuple[float, dict] | None = None


def users_path() -> Path:
    return config.CONFIG_DIR / "users.toml"


# Both paths live in config.py so the CLI, the web UI and the MCP tools cannot drift.
profile_path = config.profile_path
history_dir = config.history_dir


def slug_for(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")[:32]
    return slug or "person"


def clean_devices(items) -> list[str]:
    """Bare entries only: strip whitespace, schemes, brackets and trailing dots."""
    out = []
    for raw in items if isinstance(items, list) else str(items or "").splitlines():
        d = str(raw).strip().lower()
        d = re.sub(r"^[a-z]+://", "", d).strip("[]").rstrip("./")
        if d and d not in out:
            out.append(d)
    return out


def load() -> dict[str, dict]:
    """`{slug: {name, devices}}`, always including the owner."""
    people: dict[str, dict] = {DEFAULT: {"name": "Me", "devices": []}}
    p = users_path()
    if p.exists():
        try:
            with open(p, "rb") as f:
                raw = tomllib.load(f).get("users", {})
        except (OSError, tomllib.TOMLDecodeError):
            raw = {}
        for slug, data in raw.items():
            if not isinstance(data, dict) or not re.fullmatch(r"[a-z0-9-]{1,32}", slug or ""):
                continue
            name = str(data.get("name") or slug).strip() or slug
            people[slug] = {"name": name, "devices": clean_devices(data.get("devices", []))}
    return people


def save(people: dict[str, dict]) -> None:
    p = users_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"users": {s: {"name": v["name"], "devices": clean_devices(v.get("devices", []))}
                      for s, v in people.items() if s != DEFAULT or v.get("devices")}}
    with open(p, "wb") as f:
        tomli_w.dump(data, f)
    try:
        p.chmod(0o600)
    except OSError:
        pass


def roster() -> list[dict]:
    people = load()
    return [{"slug": s, "name": people[s]["name"]} for s in sorted(people, key=lambda s: (s != DEFAULT, people[s]["name"].lower()))]


def add(name: str, devices=None) -> str:
    """Create a person (profile file and history dir are made on first use)."""
    name = str(name).strip()
    if not name:
        raise ValueError("a person needs a name")
    people = load()
    slug = slug_for(name)
    base, n = slug, 2
    while slug in people:
        slug, n = f"{base}-{n}", n + 1
    people[slug] = {"name": name, "devices": clean_devices(devices or [])}
    save(people)
    return slug


def remove(slug: str, with_history: bool = False) -> None:
    if slug == DEFAULT:
        raise ValueError("the owner profile cannot be removed")
    people = load()
    if slug not in people:
        raise ValueError(f"no such person {slug!r}")
    people.pop(slug)
    save(people)
    if with_history:
        shutil.rmtree(history_dir(slug), ignore_errors=True)
    profile_path(slug).unlink(missing_ok=True)
    parent = profile_path(slug).parent
    try:
        parent.rmdir()
    except OSError:
        pass


def rename(slug: str, name: str) -> None:
    people = load()
    if slug not in people:
        raise ValueError(f"no such person {slug!r}")
    people[slug]["name"] = str(name).strip() or people[slug]["name"]
    save(people)


def set_devices(slug: str, devices) -> list[str]:
    people = load()
    if slug not in people:
        raise ValueError(f"no such person {slug!r}")
    people[slug]["devices"] = clean_devices(devices)
    save(people)
    return people[slug]["devices"]


def _tailnet_bin() -> str:
    return os.environ.get("PLAINSIGHT_TAILSCALE") or shutil.which("tailscale") or ""


def tailnet() -> dict[str, dict]:
    """`{address: {login, host}}` from `tailscale status --json`, cached briefly.

    Empty when there is no tailscale (a laptop with the app open locally, a Glama sandbox):
    detection then falls back to the cookie, then to the owner. Never raises.
    """
    global _tailnet_cache
    now = time.time()
    if _tailnet_cache and now - _tailnet_cache[0] < _TAILNET_TTL:
        return _tailnet_cache[1]
    out: dict[str, dict] = {}
    binary = _tailnet_bin()
    if binary:
        try:
            raw = subprocess.run([binary, "status", "--json"], capture_output=True, timeout=4, check=False)
            data = json.loads(raw.stdout or b"{}") if raw.returncode == 0 else {}
            logins = {str(k): str(v.get("LoginName", "")).lower() for k, v in (data.get("User") or {}).items()}
            nodes = [data.get("Self") or {}] + list((data.get("Peer") or {}).values())
            for node in nodes:
                login = logins.get(str(node.get("UserID")), "")
                host = str(node.get("HostName") or str(node.get("DNSName", "")).split(".")[0]).lower()
                for ip in node.get("TailscaleIPs") or []:
                    out[str(ip).lower()] = {"login": login, "host": host}
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
            out = {}
    _tailnet_cache = (now, out)
    return out


def _address(headers) -> str:
    """The calling tailnet address, as Serve put it in X-Forwarded-For.

    Serve *overwrites* that header (verified: a forged value is replaced, not appended), so
    nothing here has to distrust it. Works with a dict and with the email.message.Message that
    `BaseHTTPRequestHandler.headers` is.
    """
    raw = headers.get("X-Forwarded-For") or headers.get("X-Real-IP") or ""
    return str(raw).split(",")[0].strip("[] ").lower()


def detect(headers) -> str:
    """The person this request is from, by address, tailnet login or peer hostname."""
    addr = _address(headers)
    if not addr:
        return DEFAULT
    node = tailnet().get(addr, {})
    # A shared (sharee) node hides its owner: tailscale reports no login, no hostname and no
    # OS, only the address (HostName becomes "device-of-shared-to-user"). Matching the address
    # itself is therefore the only way to identify a guest who joined by device sharing.
    keys = ({addr, node.get("login", ""), node.get("host", "")} - {"", "device-of-shared-to-user"})
    for slug, person in load().items():
        if keys & set(person["devices"]):
            return slug
    return DEFAULT


def cookie(headers) -> str:
    jar = SimpleCookie()
    try:
        jar.load(headers.get("Cookie") or "")
    except Exception:                       # a malformed cookie header is not a reason to 500
        return ""
    morsel = jar.get(COOKIE)
    return (morsel.value if morsel else "").strip()


def identify(headers) -> tuple[str, bool]:
    """`(slug, can_switch)` for a request.

    Switching is allowed only from a device that resolves to the owner, so the picker cannot
    be used to read somebody else's profile (or history) by hand-editing a cookie.
    """
    auto = detect(headers)
    can_switch = auto == DEFAULT
    picked = cookie(headers)
    if can_switch and picked and picked in load():
        return picked, True
    return auto, can_switch


def tailnet_hint() -> str:
    """One line for `plainsight user list`: why detection is (not) available."""
    binary = _tailnet_bin()
    if not binary:
        return "tailscale: not found — detection by device is off (set PLAINSIGHT_TAILSCALE)"
    nodes = tailnet()
    return f"tailscale: {binary} — {len(nodes)} known address(es)" if nodes else \
        f"tailscale: {binary} found but it reported nothing (is tailscaled running?)"
