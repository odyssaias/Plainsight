"""The MCP surface: everything the web UI can change must be reachable by an agent, and a
refusal must say what to do instead (a bare "Error executing tool" makes an agent retry blindly).

The unit tests cover the helpers in profile.py (the single normaliser); the stdio tests start the
real server the way a client does and check what lands on disk.
"""
from __future__ import annotations

import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import tomllib

import pytest

from plainsight import __version__, catalog, llm, profile
from plainsight.config import PROVIDER_NAMES, mask_config, merge_config, normalise_domain
from plainsight.web import _clean_profile

ROOT = pathlib.Path(__file__).resolve().parents[1]
WRITE_TOOLS = {"set_care", "set_stance", "set_deal_breaker", "add_category", "remove_category",
               "add_question", "remove_question", "apply_preset", "configure_sources", "set_llm"}
READ_TOOLS = {"check_subject", "list_categories", "show_profile", "show_config"}


# ------------------------------------------------------------------ shared normaliser

def test_web_and_mcp_share_one_normaliser():
    assert _clean_profile is profile.clean_profile


def test_provider_names_match_the_llm_registry():
    assert set(PROVIDER_NAMES) == set(llm.PROVIDERS)


# ------------------------------------------------------------------ values

def test_care_is_validated_not_clamped_silently():
    p = profile.clean_profile({})
    assert profile.set_care(p, "privacy", 5)["care"]["privacy"] == 5
    with pytest.raises(ValueError, match=r"0\.\.5"):
        profile.set_care(p, "privacy", 9)
    with pytest.raises(ValueError, match="no category"):
        profile.set_care(p, "no_such_category", 3)


def test_unknown_fact_suggests_the_real_id():
    with pytest.raises(ValueError, match="priv.sells_data"):
        profile.set_stance(profile.clean_profile({}), "priv.sell_data", -1)


def test_stance_accepts_words_and_deal_breakers_toggle():
    p = profile.set_stance(profile.clean_profile({}), "priv.sells_data", "avoid")
    assert p["stances"]["priv.sells_data"] == -1
    p = profile.set_deal_breaker(p, "priv.sells_data")
    assert p["deal_breakers"] == ["priv.sells_data"]
    p = profile.set_deal_breaker(p, "priv.sells_data", False)
    assert p["deal_breakers"] == []


def test_add_category_returns_ids_and_removal_drops_its_values():
    p, cid = profile.add_category(profile.clean_profile({}), "Local sourcing",
                                  ["Does it buy locally?", "Does it make things where it sells them?"])
    cat = next(c for c in p["custom_categories"] if c["id"] == cid)
    fids = [f["id"] for f in cat["facts"]]
    assert fids == ["custom.local_sourcing.q1", "custom.local_sourcing.q2"]
    assert p["care"].get(cid) is None and not p["stances"]           # neutral until asked

    p = profile.set_stance(p, fids[0], 1)
    p = profile.set_care(p, cid, 4)
    p = profile.set_deal_breaker(p, fids[0])
    p = profile.remove_category(p, cid)
    assert p["custom_categories"] == [] and p["care"] == {} and p["stances"] == {} and p["deal_breakers"] == []


def test_add_category_refuses_an_empty_question_list():
    with pytest.raises(ValueError, match="at least one"):
        profile.add_category(profile.clean_profile({}), "Empty", [])


def test_custom_questions_are_deduped_and_removable():
    p = profile.clean_profile({})
    p = profile.add_question(p, "Does it use forced arbitration?", deal_breaker=True)
    p = profile.add_question(p, "does it USE forced arbitration?")
    assert len(p["custom_questions"]) == 1
    assert p["custom_questions"][0]["deal_breaker"] is True
    p = profile.add_question(p, "Does it test on animals?")
    with pytest.raises(ValueError, match="several"):
        profile.remove_question(p, "Does it")
    p = profile.remove_question(p, "forced arbitration")
    assert [c["q"] for c in p["custom_questions"]] == ["Does it test on animals?"]
    with pytest.raises(ValueError, match="no question matching"):
        profile.remove_question(p, "nothing like this")


def test_preset_applies_and_undoes():
    name = "privacy_first"
    p = profile.use_preset(profile.clean_profile({}), name)
    assert name in p["presets"] and p["care"]
    p = profile.use_preset(p, name, remove=True)
    assert p["presets"] == [] and p["care"] == {}
    with pytest.raises(ValueError, match="unknown preset"):
        profile.use_preset(p, "not_a_preset")


# ------------------------------------------------------------------ settings

def test_domains_are_normalised_and_config_refuses_unknown_values():
    assert normalise_domain("https://www.Example.com/path?q=1") == "example.com"
    cfg = merge_config({"llm": {"provider": "ollama", "model": "m", "base_url": "", "api_key": "",
                                "api_key_env": ""},
                        "sources": {"mode": "curated", "custom_sites": [], "disabled_sites": [],
                                    "search_provider": "yahoo"},
                        "verify": {"provider": ""}, "alternatives": {}},
                       {"sources": {"custom_sites": ["https://www.example.com/x"]}})
    assert cfg["sources"]["custom_sites"] == ["example.com"]
    with pytest.raises(ValueError, match="unknown provider"):
        merge_config(cfg, {"llm": {"provider": "gemini"}})
    with pytest.raises(ValueError, match="unknown source mode"):
        merge_config(cfg, {"sources": {"mode": "wide"}})


def test_mask_config_never_echoes_a_key():
    cfg = merge_config({"llm": {"provider": "ollama", "model": "m", "base_url": "", "api_key": "sk-secret",
                                "api_key_env": ""},
                        "sources": {"mode": "curated", "custom_sites": [], "disabled_sites": [],
                                    "search_provider": "yahoo"},
                        "verify": {"provider": ""}, "alternatives": {}}, {})
    masked = mask_config(cfg)
    assert masked["llm"]["api_key"] == "" and masked["llm"]["api_key_set"] is True
    assert "sk-secret" not in json.dumps(masked)


# ------------------------------------------------------------------ over stdio, as a client

class Client:
    def __init__(self, proc: subprocess.Popen):
        self.p = proc
        self.n = 0
        self.lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.p.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, obj: dict):
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def recv(self, id_: int, timeout: float = 30):
        while True:
            line = self.lines.get(timeout=timeout)
            assert line is not None, "server closed: " + (self.p.stderr.read() if self.p.stderr else "")
            line = line.strip()
            if not line.startswith("{"):
                continue                                   # warnings on stdout, if any
            msg = json.loads(line)
            if msg.get("id") == id_:
                return msg

    def request(self, method: str, params: dict | None = None) -> dict:
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        return self.recv(self.n)

    def call(self, tool: str, /, **args) -> tuple[bool, str]:
        res = self.request("tools/call", {"name": tool, "arguments": args})["result"]
        body = (res.get("content") or [{}])[0].get("text") or ""
        return bool(res.get("isError")), body


@pytest.fixture()
def server(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    env.update(PLAINSIGHT_HOME=str(tmp_path), PLAINSIGHT_CACHE=str(tmp_path / "cache"))
    console = pathlib.Path(sys.executable).with_name("plainsight")
    cmd = ([str(console), "mcp"] if console.exists()
           else [sys.executable, "-c", "from plainsight.mcp_server import run; run()"])
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=env, bufsize=1)
    client = Client(proc)
    init = client.request("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                         "clientInfo": {"name": "pytest", "version": "0"}})["result"]
    assert init["serverInfo"] == {"name": "plainsight", "version": __version__}
    client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    yield client, tmp_path
    proc.kill()
    proc.wait(timeout=10)


def test_stdio_exposes_reading_and_writing_tools(server):
    client, _ = server
    tools = {t["name"]: t for t in client.request("tools/list")["result"]["tools"]}
    assert READ_TOOLS | WRITE_TOOLS <= set(tools)
    assert len(tools) == len(READ_TOOLS | WRITE_TOOLS)
    for name in sorted(tools):
        assert len(tools[name].get("description") or "") > 40, f"{name} needs a real description"


def test_stdio_tools_describe_output_shape_and_usage(server):
    """Tool-description quality: a tool with no outputSchema and no "when to use this" sentence leaves an
    agent guessing what it gets back and when to pick it over a sibling tool."""
    client, _ = server
    tools = {t["name"]: t for t in client.request("tools/list")["result"]["tools"]}
    for name, tool in tools.items():
        assert tool.get("outputSchema"), f"{name} declares no outputSchema"
        desc = tool["description"]
        assert "Use " in desc, f"{name} does not say when to use it"
        assert len(desc) > 200, f"{name} describes neither its output nor its alternatives"

    read = tools["show_profile"]["annotations"]
    assert read["readOnlyHint"] is True and read["idempotentHint"] is True
    assert tools["check_subject"]["annotations"]["openWorldHint"] is True
    assert tools["remove_category"]["annotations"]["destructiveHint"] is True
    assert tools["set_care"]["annotations"]["readOnlyHint"] is False
    # the profile shape is spelled out, and the sibling that shows the catalog is named
    profile_desc = tools["show_profile"]["description"]
    assert "Shape:" in profile_desc and "list_categories" in profile_desc


def test_stdio_edits_persist_to_the_profile(server):
    client, home = server
    err, body = client.call("set_care", category="privacy", level=5)
    assert not err, body
    assert json.loads(body)["care"] == 5
    err, body = client.call("add_category", name="Local sourcing", questions=["Does it buy locally?"])
    assert not err, body
    cid = json.loads(body)["category"]
    fid = json.loads(body)["facts"][0]["id"]
    assert not client.call("set_stance", fact=fid, stance=1)[0]
    saved = tomllib.loads((home / "profile.toml").read_text())
    assert saved["care"]["privacy"] == 5
    assert saved["stances"][fid] == 1
    assert [c["id"] for c in saved["custom_categories"]] == [cid]


def test_stdio_refusal_explains_and_leaves_nothing_behind(server):
    client, home = server
    err, body = client.call("set_care", category="no_such", level=3)
    assert err and "no category" in body
    err, body = client.call("set_stance", fact="priv.sell_data", stance=-1)
    assert err and "priv.sells_data" in body          # names the id it probably meant
    assert not (home / "profile.toml").exists()


def test_stdio_sources_and_llm_are_shared_with_the_web_config(server):
    client, home = server
    err, body = client.call("configure_sources", add=["https://www.Example.com/x"],
                            disable=["wikipedia.org"], mode="custom")
    assert not err, body
    err, body = client.call("set_llm", provider="openai", model="qwen3:8b",
                            base_url="http://127.0.0.1:11434/v1", api_key_env="OPENROUTER_API_KEY")
    assert not err, body
    cfg = tomllib.loads((home / "config.toml").read_text())
    assert cfg["sources"]["custom_sites"] == ["example.com"]
    assert "wikipedia.org" in cfg["sources"]["disabled_sites"]
    assert cfg["sources"]["mode"] == "custom"
    assert cfg["llm"]["provider"] == "openai" and cfg["llm"]["api_key_env"] == "OPENROUTER_API_KEY"

    err, body = client.call("show_config")
    assert not err and "sk-" not in body and json.loads(body)["llm"]["api_key"] == ""
