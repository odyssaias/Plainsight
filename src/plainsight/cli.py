from __future__ import annotations

import argparse
import json
import os
import sys

from . import catalog
from . import users
from .config import CONFIG_PATH, PROFILE_PATH, load_config, load_profile, profile_path, save_config, save_profile
from .models import KINDS, Subject
from .profile import apply_presets


def _cfg_set(cfg: dict, dotted: str, value: str):
    sec, key = dotted.split(".", 1)
    if sec not in cfg or key not in cfg[sec]:
        raise SystemExit(f"unknown setting {dotted}. Known: " + ", ".join(f"{s}.{k}" for s in cfg for k in cfg[s]))
    cur = cfg[sec][key]
    if isinstance(cur, bool):
        value = value.lower() in ("1", "true", "yes", "on")
    elif isinstance(cur, int):
        value = int(value)
    elif isinstance(cur, list):
        value = [v.strip() for v in value.split(",") if v.strip()]
    cfg[sec][key] = value


def main(argv=None):
    ap = argparse.ArgumentParser(prog="plainsight", description="Check a company/product/service/place against what YOU care about, with sources.")
    sub = ap.add_subparsers(dest="cmd")

    c = sub.add_parser("check", help="check a subject")
    c.add_argument("name")
    c.add_argument("--kind", choices=KINDS, default="company")
    c.add_argument("--site", default="", help="official domain, e.g. example.com (auto-detected if omitted)")
    c.add_argument("--near", default="", help="for places: city/area")
    c.add_argument("--mode", choices=["curated", "custom", "open"], help="source mode for this run")
    c.add_argument("--no-verify", action="store_true", help="skip the quote double-checking pass (faster, less accurate)")
    c.add_argument("--json", action="store_true")
    c.add_argument("--verbose", "-v", action="store_true")

    sv = sub.add_parser("serve", help="start the web UI")
    sv.add_argument("--port", type=int, default=8777)
    sv.add_argument("--no-browser", action="store_true")
    sub.add_parser("mcp", help="run as an MCP server (stdio)")
    sub.add_parser("doctor", help="test the AI connection and show config")

    cf = sub.add_parser("config", help="show or set config, e.g. config set llm.provider openai")
    cf.add_argument("action", choices=["show", "set"])
    cf.add_argument("key", nargs="?")
    cf.add_argument("value", nargs="?")

    pr = sub.add_parser("profile", help="what you care about")
    pr.add_argument("action", choices=["show", "presets", "add-preset", "remove-preset", "care", "stance", "breaker", "ask",
                                       "add-category", "remove-category", "instructions", "reset"])
    pr.add_argument("args", nargs="*")
    pr.add_argument("--user", default="me", help="whose profile to edit (see: plainsight user list)")

    pu = sub.add_parser("user", help="people who share this install, one values profile each")
    pu.add_argument("action", choices=["list", "add", "remove", "rename", "device", "whoami"])
    pu.add_argument("args", nargs="*")

    a = ap.parse_args(argv)
    if a.cmd == "config":
        cfg = load_config()
        if a.action == "set":
            _cfg_set(cfg, a.key, a.value)
            save_config(cfg)
        shown = json.loads(json.dumps(cfg))
        for sec in shown.values():
            for k in list(sec):
                if "key" in k and sec[k] and not k.endswith("_env"):
                    sec[k] = "********"
        print(f"# {CONFIG_PATH}")
        print(json.dumps(shown, indent=2))
    elif a.cmd == "user":
        x = a.args
        if a.action == "list":
            print(f"# {users.users_path()}")
            for person in users.roster():
                devices = users.load()[person["slug"]]["devices"]
                prof = "profile yes" if profile_path(person["slug"]).exists() else "no profile yet"
                print(f"  {person['slug']:<14} {person['name']:<20} {prof:<18} devices: {', '.join(devices) or '-'}")
            print(users.tailnet_hint())
        elif a.action == "add":
            if not x:
                raise SystemExit('usage: user add "Sam" [device ...]   (device = tailscale login, hostname or 100.x address)')
            slug = users.add(x[0], x[1:])
            print(f"added {slug} (empty profile: it starts from the neutral defaults)")
        elif a.action == "remove":
            if not x:
                raise SystemExit("usage: user remove <slug>")
            users.remove(x[0])
            print(f"removed {x[0]}")
        elif a.action == "rename":
            if len(x) < 2:
                raise SystemExit('usage: user rename <slug> "New name"')
            users.rename(x[0], x[1])
        elif a.action == "device":          # user device sam add sam@example.com
            if len(x) < 3 or x[1] not in ("add", "remove"):
                raise SystemExit('usage: user device <slug> add|remove <login|hostname|100.x>')
            cur = users.load().get(x[0], {}).get("devices", [])
            want = users.clean_devices([x[2]])
            left = [d for d in cur if d not in want] if x[1] == "remove" else cur
            print("devices now: " + (", ".join(users.set_devices(x[0], left if x[1] == "remove" else cur + want)) or "-"))
        elif a.action == "whoami":      # user whoami 100.101.102.103
            addr = x[0] if x else os.environ.get("PLAINSIGHT_XFF", "")
            who = users.detect({"X-Forwarded-For": addr})
            print(f"{addr or '(no address)'} -> {who}" + ("" if addr else "  (no address means the owner)"))
    elif a.cmd == "profile":
        if a.user not in {p["slug"] for p in users.roster()}:
            raise SystemExit(f"no such person {a.user!r}: plainsight user list")
        p = load_profile(a.user)
        x = a.args
        cats, facts = catalog.effective_categories(p), catalog.effective_facts(p)
        if a.action == "presets":
            for n, d in catalog.presets().items():
                print(f"  {n:<22} {d['description']}")
            return
        if a.action == "add-preset":
            apply_presets(p, x)
        elif a.action == "remove-preset":
            from .profile import remove_preset
            for n in x:
                remove_preset(p, n)
        elif a.action == "care":       # profile care privacy 5
            if x[0] not in cats:
                raise SystemExit("categories: " + ", ".join(cats))
            p["care"][x[0]] = max(0, min(5, int(x[1])))
        elif a.action == "stance":     # profile stance priv.sells_data -1
            if x[0] not in facts:
                raise SystemExit(f"unknown fact {x[0]}")
            p["stances"][x[0]] = int(x[1])
        elif a.action == "breaker":
            if x[0] not in facts:
                raise SystemExit(f"unknown fact {x[0]}")
            if x[0] not in p["deal_breakers"]:
                p["deal_breakers"].append(x[0])
        elif a.action == "ask":        # profile ask "Does it ...?" -1 [breaker]
            p["custom_questions"].append({"q": x[0], "stance": int(x[1]) if len(x) > 1 else -1, "deal_breaker": "breaker" in x[2:]})
        elif a.action == "add-category":    # profile add-category "Local sourcing" "Does it buy locally?" "..."
            if len(x) < 2:
                raise SystemExit('usage: profile add-category "Category name" "Question?" ["Question?" ...]')
            raw = list(p.get("custom_categories") or [])
            before = {c["id"] for c in catalog.clean_custom_categories(raw)}
            raw.append({"name": x[0], "blurb": f"Your own category: {x[0]}", "facts": [{"q": q} for q in x[1:]]})
            p["custom_categories"] = catalog.clean_custom_categories(raw)
            new = [c["id"] for c in p["custom_categories"] if c["id"] not in before]
            if not new:
                raise SystemExit("could not add that category: the name clashes with an existing one, or it has no questions")
            print(f"added category: {new[0]}")
        elif a.action == "remove-category":
            current = catalog.clean_custom_categories(p.get("custom_categories"))
            p["custom_categories"] = [c for c in current if c["id"] != x[0]]
            if len(p["custom_categories"]) == len(current):
                raise SystemExit(f"no custom category {x[0]!r}")
        elif a.action == "instructions":
            p["instructions"] = " ".join(x)
        elif a.action == "reset":
            p = {"care": {}, "stances": {}, "deal_breakers": [], "custom_questions": [], "custom_categories": [],
                 "instructions": "", "presets": []}
        if a.action != "show":
            save_profile(p, a.user)
        print(f"# {profile_path(a.user)}")
        print(json.dumps(p, indent=2))
    elif a.cmd == "doctor":
        from .llm import LLMError, make_llm
        cfg = load_config()
        print(f"config: {CONFIG_PATH}\nprofile: {PROFILE_PATH}")
        try:
            print(make_llm(cfg).check())
        except LLMError as e:
            sys.exit(f"AI connection failed: {e}")
    elif a.cmd == "check":
        from . import render
        from .llm import LLMError
        from .pipeline import check, to_dict
        cfg = load_config()
        if a.mode:
            cfg["sources"]["mode"] = a.mode
        if a.no_verify:
            cfg["verify"]["enabled"] = False
        subj = Subject(a.name, a.kind, a.site, a.near)
        try:
            rep = check(subj, cfg, log=lambda m: print(m, file=sys.stderr))
        except LLMError as e:
            sys.exit(f"error: {e}")
        print(json.dumps(to_dict(rep), indent=1) if a.json else render.text(rep, verbose=a.verbose))
    elif a.cmd == "serve":
        from .web import serve
        serve(a.port, not a.no_browser)
    elif a.cmd == "mcp":
        from .mcp_server import run
        run()
    else:                                   # no command (e.g. double-clicked binary): open the app
        from .web import serve
        serve(8777, True)


if __name__ == "__main__":
    main()
