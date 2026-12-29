"""The Glama build spec must start the stdio MCP server, not the web UI.

Glama builds this repo with its own generated Dockerfile (``uv sync``, then ``cmdArguments``
behind ``mcp-proxy``, which speaks stdio to the child and HTTP to the checker).  A bare
``plainsight`` serves the web UI on 127.0.0.1:8777 and never answers an MCP ``initialize``,
so the check image died after 60s with

    [mcp-proxy] ignoring non-JSON output [ 'plainsight is running at http://127.0.0.1:8777' ]
    could not start the proxy SdkError: Request timed out

The live spec lives in a web form (``/mcp/servers/odyssaias/Plainsight/admin/dockerfile``),
so ``glama.json`` is a tracked copy and these tests are cheap offline guards on it.
"""
from __future__ import annotations

import json
import pathlib
import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / "glama.json").read_text(encoding="utf-8"))
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_build_step_creates_the_virtualenv():
    assert "uv sync" in SPEC["buildSteps"]


def test_arguments_are_framed_by_the_stdio_bridge():
    args = SPEC["cmdArguments"]
    assert args[:2] == ["mcp-proxy", "--"], "Glama pings HTTP; the child must speak stdio"
    assert len(args) > 2, "the bridge needs a command behind it"


def test_child_is_the_console_script_this_project_defines():
    args = SPEC["cmdArguments"]
    spawned = [a for a in args[2:] if not a.startswith("-")]
    # either `uv run plainsight ...` or the absolute venv script Glama's build produces
    assert spawned[0] == "uv" or spawned[0].endswith("/plainsight")
    assert "plainsight" in PYPROJECT["project"]["scripts"]


def test_stdio_subcommand_is_requested():
    args = SPEC["cmdArguments"]
    assert args[-1] == "mcp", "`plainsight` with no subcommand starts the web UI and hangs the proxy"


def test_cli_still_defines_that_subcommand():
    cli = (ROOT / "src" / "plainsight" / "cli.py").read_text(encoding="utf-8")
    assert 'sub.add_parser("mcp"' in cli
    server = (ROOT / "src" / "plainsight" / "mcp_server.py").read_text(encoding="utf-8")
    assert 'mcp.run("stdio")' in server


def test_no_web_ui_arguments_leaked_in():
    args = SPEC["cmdArguments"]
    assert "serve" not in args
    assert "--port" not in args
