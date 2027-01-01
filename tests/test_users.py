"""Per-person profiles: one values profile and one history each, detected from the device."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from plainsight import config, users, web


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway CONFIG_DIR/HISTORY_DIR, the way PLAINSIGHT_HOME would set it."""
    cfg = tmp_path / "config"
    hist = tmp_path / "data" / "history"
    monkeypatch.setattr(config, "CONFIG_DIR", cfg)
    monkeypatch.setattr(config, "CONFIG_PATH", cfg / "config.toml")
    monkeypatch.setattr(config, "PROFILE_PATH", cfg / "profile.toml")
    monkeypatch.setattr(config, "HISTORY_DIR", hist)
    monkeypatch.setattr(web, "HISTORY_DIR", hist)
    monkeypatch.setattr(users, "_tailnet_cache", None)
    return tmp_path


def _tailnet(monkeypatch, mapping):
    monkeypatch.setattr(users, "tailnet", lambda: mapping)


def test_owner_keeps_the_original_paths(home):
    assert config.profile_path() == config.PROFILE_PATH
    assert config.profile_path("me") == config.PROFILE_PATH
    assert config.history_dir() == config.HISTORY_DIR
    assert config.profile_path("sam") == config.CONFIG_DIR / "users" / "sam" / "profile.toml"
    assert config.history_dir("sam") == config.HISTORY_DIR / "sam"


def test_add_allocates_unique_slugs_and_keeps_devices(home):
    assert users.add("Sam") == "sam"
    assert users.add("Sam") == "sam-2"
    assert users.add("  Sam O'Neil ") == "sam-o-neil"
    users.set_devices("sam", ["Sam@Example.com", "100.101.102.103"])
    people = users.load()
    assert people["sam"]["devices"] == ["sam@example.com", "100.101.102.103"]
    assert [p["slug"] for p in users.roster()] == ["me", "sam", "sam-2", "sam-o-neil"]


def test_owner_cannot_be_removed_but_others_can(home):
    slug = users.add("Sam")
    with pytest.raises(ValueError):
        users.remove("me")
    config.save_profile({"care": {"privacy": 4}}, slug)
    users.remove(slug)
    assert slug not in users.load()
    assert not config.profile_path(slug).exists()


def test_clean_devices(capsys):
    assert users.clean_devices(["https://Sam@Example.com/", "[fd7a::1]", " pixel-10a-1. ", "sam@example.com", ""]) == \
        ["sam@example.com", "fd7a::1", "pixel-10a-1"]
    assert users.clean_devices("one\ntwo") == ["one", "two"]


def test_detect_by_login_hostname_or_address(home, monkeypatch):
    users.add("Sam", ["sam@example.com"])
    users.add("Ada", ["desk-laptop"])
    _tailnet(monkeypatch, {
        "100.1.2.3": {"login": "sam@example.com", "host": "pixel-10a-1"},
        "100.4.5.6": {"login": "ada@example.com", "host": "desk-laptop"},
        "100.7.8.9": {"login": "stranger@example.com", "host": "other"},
    })
    assert users.detect({"X-Forwarded-For": "100.1.2.3"}) == "sam"
    assert users.detect({"X-Forwarded-For": "100.4.5.6, 127.0.0.1"}) == "ada"
    assert users.detect({"X-Forwarded-For": "100.7.8.9"}) == "me"       # unmapped device = owner
    assert users.detect({"X-Forwarded-For": ""}) == "me"                # local use
    assert users.detect({}) == "me"


def test_a_shared_guest_is_matched_by_address_alone(home, monkeypatch):
    """A sharee node hides its owner: tailscale reports that placeholder hostname and no login."""
    users.add("Guest", ["100.125.25.113"])
    _tailnet(monkeypatch, {"100.125.25.113": {"login": "", "host": "device-of-shared-to-user"}})
    assert users.detect({"X-Forwarded-For": "100.125.25.113"}) == "guest"
    assert users.detect({"X-Forwarded-For": "100.125.25.114"}) == "me"


def test_no_tailscale_falls_back_to_the_owner(home, monkeypatch):
    users.add("Sam", ["sam@example.com"])
    _tailnet(monkeypatch, {})
    assert users.detect({"X-Forwarded-For": "100.1.2.3"}) == "me"


def test_a_guest_cannot_switch_profiles_with_a_cookie(home, monkeypatch):
    users.add("Sam", ["sam@example.com"])
    users.set_devices("me", ["owner@example.com"])
    _tailnet(monkeypatch, {"100.1.2.3": {"login": "sam@example.com", "host": "pixel"},
                           "100.9.9.9": {"login": "owner@example.com", "host": "fedora"}})
    guest, switchable = users.identify({"X-Forwarded-For": "100.1.2.3", "Cookie": "ps_user=me"})
    assert (guest, switchable) == ("sam", False)
    owner, switchable = users.identify({"X-Forwarded-For": "100.9.9.9", "Cookie": "ps_user=sam"})
    assert (owner, switchable) == ("sam", True)          # the owner may look at Sam's values
    assert users.identify({"X-Forwarded-For": "100.9.9.9", "Cookie": "ps_user=nope"}) == ("me", True)
    assert users.identify({"X-Forwarded-For": "100.9.9.9", "Cookie": "ps_user=../../etc"}) == ("me", True)


def test_profiles_and_history_do_not_cross(home):
    slug = users.add("Sam")
    config.save_profile({"care": {"privacy": 5}}, slug)
    config.save_profile({"care": {"privacy": 1}})
    assert config.load_profile(slug)["care"] == {"privacy": 5}
    assert config.load_profile()["care"] == {"privacy": 1}
    rep = {"subject": {"name": "Acme Co", "kind": "company"}, "overall": 50, "verdict": "Mixed"}
    rid = web._save_report(rep, slug)
    assert (config.HISTORY_DIR / slug / f"{rid}.json").exists()
    assert [r["id"] for r in web._history(slug)] == [rid]
    assert web._history() == []
    web._save_report(rep)                                # the owner writes to their own dir
    assert len(web._history()) == 1
    assert not (config.HISTORY_DIR / f"{rid}.json").exists() or len(web._history()) == 1


def _serve(monkeypatch, **kw):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = srv.server_address[1]
    srv.RequestHandlerClass = web.make_handler(port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}"


def test_web_api_scopes_people_and_refuses_escalation(home, monkeypatch):
    users.add("Sam", ["sam@example.com"])
    users.set_devices("me", ["owner@example.com"])
    _tailnet(monkeypatch, {"100.1.2.3": {"login": "sam@example.com", "host": "pixel"},
                           "100.9.9.9": {"login": "owner@example.com", "host": "fedora"}})
    srv, base = _serve(monkeypatch)
    guest = {"X-Forwarded-For": "100.1.2.3"}
    owner = {"X-Forwarded-For": "100.9.9.9"}
    try:
        st = httpx.get(base + "/api/state", headers=guest, timeout=5).json()
        assert (st["user"], st["can_switch"]) == ("sam", False)
        assert [p["slug"] for p in st["people"]] == ["me", "sam"]

        st = httpx.get(base + "/api/state", headers=owner, timeout=5).json()
        assert (st["user"], st["can_switch"]) == ("me", True)

        # a guest may not name somebody else, and may not reach the owner's values
        assert httpx.post(base + "/api/user", headers=guest, json={"slug": "me"}, timeout=5).status_code == 403
        assert httpx.post(base + "/api/user", headers=guest, json={"slug": "nope"}, timeout=5).status_code == 400

        # the owner can, and the cookie sticks
        r = httpx.post(base + "/api/user", headers=owner, json={"slug": "sam"}, timeout=5)
        assert r.status_code == 200 and r.json()["user"] == "sam"
        assert "ps_user=sam" in r.headers["set-cookie"]

        # writes land on the acting person's profile only
        httpx.post(base + "/api/profile", headers=guest, json={"care": {"privacy": 5}}, timeout=5)
        assert config.load_profile("sam")["care"] == {"privacy": 5}
        assert config.load_profile()["care"] == {}

        # and the history listing follows the same person
        httpx.post(base + "/api/history/delete", headers=guest, json={"id": "20260101-000000-acme"}, timeout=5)
        assert not (config.HISTORY_DIR / "me" / "20260101-000000-acme.json").exists()
        assert not (config.HISTORY_DIR / "sam" / "20260101-000000-acme.json").exists()
    finally:
        srv.shutdown()
        srv.server_close()


def test_history_delete_is_scoped_to_the_caller(home, monkeypatch):
    slug = users.add("Sam", ["sam@example.com"])
    _tailnet(monkeypatch, {"100.1.2.3": {"login": "sam@example.com", "host": "pixel"}})
    rid = "20260101-000000-acme"
    for d in (config.HISTORY_DIR, config.HISTORY_DIR / slug):
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{rid}.json").write_text(json.dumps({"id": rid, "saved_at": 0, "report": {}}))
    srv, base = _serve(monkeypatch)
    try:
        httpx.post(base + "/api/history/delete", headers={"X-Forwarded-For": "100.1.2.3"},
                   json={"id": rid}, timeout=5)
        assert not (config.HISTORY_DIR / slug / f"{rid}.json").exists()
        assert (config.HISTORY_DIR / f"{rid}.json").exists()        # the owner's copy survives
    finally:
        srv.shutdown()
        srv.server_close()
