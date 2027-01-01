"""Local web UI + JSON API. Binds to 127.0.0.1 only; rejects cross-site and DNS-rebinding requests."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

import httpx

from . import __version__, catalog, export, users
from .config import (DEFAULT_PROFILE, HISTORY_DIR, MODES, SEARCH, SECRET_KEYS, history_dir, load_config,
                     load_profile, mask_config as _mask, merge_config as _merge_config, resolve_key,
                     save_config, save_profile)
from .llm import PROVIDERS, LLMError, make_llm
from .models import KINDS, Subject
from .profile import apply_presets, clean_profile as _clean_profile, remove_preset

LOCK = threading.Lock()                     # one check at a time: a single local model/GPU
STARTED = time.time()
STATIC = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/app.css": "app.css"}
MIME = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}


def _state(slug: str = users.DEFAULT, can_switch: bool = True) -> dict:
    cfg, profile = load_config(), load_profile(slug)
    cats = catalog.effective_categories(profile)
    return {
        "version": __version__,
        "user": slug,
        "people": users.roster(),
        "can_switch": can_switch,
        "config": _mask(cfg),
        "profile": _clean_profile(profile),
        "default_care": 3,
        "kinds": list(KINDS),
        "providers": list(PROVIDERS),
        "categories": [{"id": c.id, "name": c.name, "blurb": c.blurb, "custom": c.custom,
                        "facts": [{"id": f.id, "q": f.q, "applies": f.applies, "default": f.default} for f in c.facts]}
                       for c in cats.values()],
        "presets": catalog.presets(),
        "curated": [{"domain": x["domain"], "tier": x["tier"], "note": x.get("note", ""), "cats": x["cats"]}
                    for x in catalog.curated_sources()["site"]],
        "community": catalog.curated_sources()["community"]["domains"],
    }


def _hist_dir(slug: str = users.DEFAULT):
    '''Per-person history. HISTORY_DIR stays module-level so a test can point it elsewhere.'''
    return history_dir(slug, base=HISTORY_DIR)


def _save_report(rep: dict, slug: str = users.DEFAULT) -> str:
    d = _hist_dir(slug)
    d.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", rep["subject"]["name"].lower()).strip("-")[:40] or "report"
    rid = f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}"
    (d / f"{rid}.json").write_text(json.dumps({"id": rid, "saved_at": time.time(), "report": rep}))
    return rid


def _history(slug: str = users.DEFAULT) -> list[dict]:
    d = _hist_dir(slug)
    out = []
    for p in sorted(d.glob("*.json"), reverse=True)[:200] if d.exists() else []:
        try:
            d = json.loads(p.read_text())
            r = d["report"]
            out.append({"id": d["id"], "saved_at": d["saved_at"], "name": r["subject"]["name"], "kind": r["subject"]["kind"],
                        "overall": r["overall"], "verdict": r["verdict"], "mode": r.get("source_mode")})
        except (OSError, KeyError, json.JSONDecodeError):
            continue
    return out


def _ollama_models(cfg: dict) -> list[str]:
    base = (cfg["llm"].get("base_url") or "http://localhost:11434").rstrip("/") if cfg["llm"]["provider"] == "ollama" \
        else "http://localhost:11434"
    try:
        r = httpx.get(base + "/api/tags", timeout=3)
        return sorted(m["name"] for m in r.json().get("models", []))
    except (httpx.HTTPError, KeyError, ValueError):
        return []


def make_handler(port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    # Reverse proxies (e.g. Tailscale Serve) reach this from a different Host.
    # Extra hosts are opt-in so the DNS-rebinding guard stays on by default.
    extra = os.environ.get("PLAINSIGHT_ALLOWED_HOSTS", "")
    allowed_hosts |= {h.strip() for h in extra.split(",") if h.strip()}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        # ---- helpers ----
        def _guard(self) -> bool:
            if self.headers.get("Host", "") not in allowed_hosts:
                self.send_error(403, "bad host")
                return False
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc not in allowed_hosts:
                self.send_error(403, "cross-origin request refused")
                return False
            return True

        def _send(self, code: int, body: bytes, ctype: str, headers: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _actor(self) -> tuple[str, bool]:
            """(person, can_switch) for this request, resolved once."""
            if not hasattr(self, "_who"):
                self._who = users.identify(self.headers)
            return self._who

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        # ---- routes ----
        def do_GET(self):
            if not self._guard():
                return
            path = urlparse(self.path).path
            if path in STATIC:
                name = STATIC[path]
                data = resources.files("plainsight").joinpath("ui", name).read_bytes()
                return self._send(200, data, MIME[name.rsplit(".", 1)[1]])
            if path == "/api/state":
                who, can_switch = self._actor()
                return self._json(_state(who, can_switch))
            if path == "/api/health":
                return self._json({"ok": True, "version": __version__, "busy": LOCK.locked(),
                                   "uptime_s": int(time.time() - STARTED)})
            if path == "/api/history":
                return self._json(_history(self._actor()[0]))
            if path.startswith("/api/history/"):
                rid = path.rsplit("/", 1)[1]
                f = _hist_dir(self._actor()[0]) / f"{rid}.json"
                if re.fullmatch(r"[a-z0-9-]+", rid) and f.exists():
                    return self._send(200, f.read_bytes(), "application/json")
                return self._json({"error": "not found"}, 404)
            if path == "/api/export":
                return self._export(parse_qs(urlparse(self.path).query), self._actor()[0])
            if path == "/api/ollama-models":
                return self._json(_ollama_models(load_config()))
            self.send_error(404)

        def _export(self, q: dict, slug: str = users.DEFAULT):
            """Download a saved report as md/txt/pdf. Reads History only: the id is validated,
            so no path from the request ever reaches the filesystem."""
            rid = (q.get("id") or [""])[0]
            fmt = (q.get("fmt") or ["md"])[0].lower()
            if fmt in ("markdown", "md"):
                fmt = "md"
            elif fmt in ("text", "plain"):
                fmt = "txt"
            if fmt not in export.FORMATS:
                return self._json({"error": f"unknown format {fmt!r}"}, 400)
            f = _hist_dir(slug) / f"{rid}.json"
            if not re.fullmatch(r"[a-z0-9-]{1,80}", rid or "") or not f.exists():
                return self._json({"error": "not found"}, 404)
            try:
                d = json.loads(f.read_text())
                rep, ts = d["report"], d.get("saved_at")
                body = export.render(rep, fmt, ts)
                name = export.filename(rep, fmt, ts)
            except (OSError, KeyError, ValueError) as e:
                return self._json({"error": f"could not read that report: {e}"}, 500)
            return self._send(200, body, export.MIME[fmt],
                              {"Content-Disposition": f'attachment; filename="{name}"'})

        def do_POST(self):
            if not self._guard():
                return
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._json({"error": "JSON only"}, 415)
            path = urlparse(self.path).path
            try:
                body = self._body()
                if path == "/api/check":
                    return self._check(body)
                if path == "/api/user":
                    return self._pick_user(body)
                if path == "/api/profile":
                    who = self._actor()[0]
                    p = _clean_profile(body)
                    save_profile(p, who)
                    return self._json(p)
                if path == "/api/profile/preset":
                    who = self._actor()[0]
                    p, name = load_profile(who), str(body.get("name", ""))
                    if name not in catalog.presets():
                        raise ValueError(f"unknown preset {name!r}")
                    if name in p.get("presets", []):
                        remove_preset(p, name)          # clicking an applied preset switches it off again
                    else:
                        apply_presets(p, [name])
                    p = _clean_profile(p)
                    save_profile(p, who)
                    return self._json(p)
                if path == "/api/profile/reset":
                    who = self._actor()[0]
                    p = json.loads(json.dumps(DEFAULT_PROFILE))
                    save_profile(p, who)
                    return self._json(p)
                if path == "/api/config":
                    cfg = _merge_config(load_config(), body)
                    save_config(cfg)
                    return self._json(_mask(cfg))
                if path == "/api/doctor":
                    cfg = _merge_config(load_config(), body)
                    which = body.get("which", "main")
                    try:
                        from .llm import make_verify_llm
                        llm = make_verify_llm(cfg) if which == "verify" else make_llm(cfg)
                        return self._json({"ok": True, "message": llm.check()})
                    except LLMError as e:
                        return self._json({"ok": False, "message": str(e)})
                if path == "/api/history/delete":
                    rid = str(body.get("id", ""))
                    f = _hist_dir(self._actor()[0]) / f"{rid}.json"
                    if re.fullmatch(r"[a-z0-9-]+", rid) and f.exists():
                        f.unlink()
                    return self._json({"ok": True})
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
                return self._json({"error": str(e)}, 400)
            self.send_error(404)

        def _pick_user(self, body: dict):
            """Set the person this browser acts as. Allowed only from one of the owner's
            devices (or for the person already detected), so a cookie cannot reach another
            person's profile or history."""
            slug = str(body.get("slug") or body.get("user") or "").strip()
            people = users.load()
            if slug not in people:
                return self._json({"error": f"unknown person {slug!r}"}, 400)
            if not self._actor()[1]:
                return self._json({"error": "switching is only allowed from one of your own devices"}, 403)
            self._who = (slug, True)
            return self._send(200, json.dumps({"user": slug, "name": people[slug]["name"]}).encode(),
                              "application/json",
                              {"Set-Cookie": f"{users.COOKIE}={slug}; Path=/; Max-Age=31536000; "
                                             "SameSite=Lax; HttpOnly"})

        def _check(self, body: dict):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            gone = [False]

            def emit(obj):
                """Stream to the page; if the tab went away, keep working silently so the result still lands in History."""
                if gone[0]:
                    return
                try:
                    self.wfile.write((json.dumps(obj) + "\n").encode())
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    gone[0] = True

            if not LOCK.acquire(blocking=False):
                return emit({"type": "error", "message": "Another check is already running. Wait for it to finish."})
            try:
                name = str(body.get("name", "")).strip()
                kind = body.get("kind", "company")
                if not name or kind not in KINDS:
                    return emit({"type": "error", "message": "Enter a name, and pick what kind of thing it is."})
                who = self._actor()[0]
                cfg = load_config()
                if body.get("mode") in MODES:
                    cfg["sources"]["mode"] = body["mode"]
                site = re.sub(r"^https?://|/.*$", "", str(body.get("site", "")).strip().lower()).removeprefix("www.")
                subj = Subject(name, kind, site, str(body.get("near", "")).strip())
                from .pipeline import check, to_dict
                rep = check(subj, cfg, profile=load_profile(who),
                            log=lambda m: emit({"type": "log", "message": m}),
                            progress=lambda i, n, label: emit({"type": "progress", "done": i, "total": n, "label": label}))
                d = to_dict(rep)
                emit({"type": "result", "report": d, "id": _save_report(d, who)})
            except (LLMError, RuntimeError, ValueError) as e:
                emit({"type": "error", "message": str(e)})
            except Exception as e:   # never leave the page hanging
                emit({"type": "error", "message": f"Unexpected error: {type(e).__name__}: {e}"})
            finally:
                LOCK.release()

    return H


def serve(port: int = 8777, open_browser: bool = True):
    srv = None
    for p in range(port, port + 10):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), make_handler(p))
            port = p
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(f"ports {port}-{port + 9} are all busy")
    url = f"http://127.0.0.1:{port}"
    print(f"plainsight is running at {url}   (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
