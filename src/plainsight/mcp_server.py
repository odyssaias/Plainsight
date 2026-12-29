"""Expose plainsight to MCP clients (any MCP-compatible client) over stdio."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import __version__, catalog, render
from .config import load_config, load_profile
from .models import Subject
from .pipeline import check as run_check, to_dict

# version matters: MCP clients and directories (Glama) show serverInfo.version, and an
# empty one reads as "unknown build" on the listing.
mcp = MCPServer("plainsight", version=__version__)


@mcp.tool()
def check_subject(name: str, kind: str = "company", site: str = "", near: str = "", source_mode: str = "") -> str:
    """Check a company, product, service, place or person against the user's saved values profile, with cited sources.
    kind: company | product | service | place | person. site: official domain if known. near: city for places.
    source_mode: curated (default, vetted sources) | custom (user's own list) | open (whole web; forum posts stay unverified)."""
    cfg = load_config()
    if source_mode:
        cfg["sources"]["mode"] = source_mode
    rep = run_check(Subject(name, kind, site, near), cfg, log=lambda m: None)
    return render.text(rep)


@mcp.tool()
def list_categories() -> str:
    """List the categories and neutral fact questions plainsight can check, including the user's own categories."""
    cats = catalog.effective_categories(load_profile())
    return "\n".join(f"{c.id}: {c.name} - {c.blurb}\n" + "\n".join(f"    {f.id}: {f.q}" for f in c.facts)
                     for c in cats.values())


@mcp.tool()
def show_profile() -> dict:
    """Show the user's current values profile (what they care about)."""
    return load_profile()


def run():
    mcp.run("stdio")
