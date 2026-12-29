"""Expose plainsight to MCP clients (any MCP-compatible client) over stdio."""
from __future__ import annotations

import functools

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, catalog, render
from . import profile as values
from .config import (load_config, load_profile, mask_config, merge_config, normalise_domain, save_config,
                     save_profile)
from .llm import LLMError
from .models import Subject
from .pipeline import check as run_check


def _explains(fn):
    """Turn a validation error into a ToolError, so the agent sees *why* instead of
    "Error executing tool set_care". A refusal that does not say what to do instead makes an
    agent retry blindly, which is worse than not having the tool."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, KeyError, LLMError) as exc:
            raise ToolError(str(exc)) from exc
    return wrapper

# version matters: MCP clients and directories (Glama) show serverInfo.version, and an
# empty one reads as "unknown build" on the listing.
mcp = MCPServer("plainsight", version=__version__)


# ------------------------------------------------------------------ reading


@mcp.tool()
@_explains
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
@_explains
def list_categories() -> str:
    """List the categories and neutral fact questions plainsight can check, including the user's own categories.
    The printed ids are what set_care takes (category ids) and set_stance / set_deal_breaker take (fact ids)."""
    cats = catalog.effective_categories(load_profile())
    return "\n".join(f"{c.id}: {c.name} - {c.blurb}\n" + "\n".join(f"    {f.id}: {f.q}" for f in c.facts)
                     for c in cats.values())


@mcp.tool()
@_explains
def show_profile() -> dict:
    """Show the user's current values profile: care per category, per-fact stances, deal-breakers,
    free-form questions, the user's own categories, applied presets and the report instructions."""
    return values.clean_profile(load_profile())


@mcp.tool()
@_explains
def show_config() -> dict:
    """Show the settings this server will use: which AI provider and model answer, how sources are chosen,
    the user's own site list, which curated sites are switched off, and the curated list itself.
    Secrets are masked; a '<name>_set' flag says whether one is stored."""
    cfg = mask_config(load_config())
    curated = catalog.curated_sources().get("site") or []
    return {
        "llm": cfg["llm"],
        "verify": cfg["verify"],
        "sources": cfg["sources"],
        "alternatives": cfg["alternatives"],
        "curated_sites": {"scored_tiers": [s["domain"] for s in curated if s.get("tier") != "community"],
                          "community_unverified": [s["domain"] for s in curated if s.get("tier") == "community"]},
        "presets_available": sorted(catalog.presets()),
    }


# ------------------------------------------------------------------ editing values
#
# Every write goes through profile.* (which normalises via clean_profile) and returns the profile
# that was actually saved, so an agent never has to guess whether its edit landed.


def _saved_profile(p: dict, **changed) -> dict:
    save_profile(p)
    return {"saved": True, **changed, "profile": p}


def _saved_config(cfg: dict, **changed) -> dict:
    save_config(cfg)
    out = mask_config(cfg)
    return {"saved": True, **changed, "llm": out["llm"], "sources": out["sources"]}


@mcp.tool()
@_explains
def set_care(category: str, level: int) -> dict:
    """Set how much the user cares about a category: 0 = not at all (its facts stop affecting the score),
    3 = default, 5 = central to their values. category is a category id from list_categories."""
    p = values.set_care(load_profile(), category, level)
    cid = str(category).strip()
    return _saved_profile(p, category=cid, care=p["care"].get(cid))


@mcp.tool()
@_explains
def set_stance(fact: str, stance: int) -> dict:
    """Say which way one fact should count for the user: -1 = its presence is bad (they avoid it),
    0 = they do not mind, +1 = its presence is good (they prefer it). fact is a fact id from list_categories.
    This is what turns a neutral question into something the score can reward or penalise."""
    p = values.set_stance(load_profile(), fact, stance)
    fid = str(fact).strip()
    return _saved_profile(p, fact=fid, stance=p["stances"].get(fid))


@mcp.tool()
@_explains
def set_deal_breaker(fact: str, enabled: bool = True) -> dict:
    """Mark (or unmark) a fact as a deal-breaker: if the subject genuinely does it, the verdict is capped
    at "Deal-breaker" and the fact weighs 3x, whatever the rest of the score says. fact is a fact id."""
    p = values.set_deal_breaker(load_profile(), fact, enabled)
    fid = str(fact).strip()
    return _saved_profile(p, fact=fid, deal_breaker=fid in p["deal_breakers"])


@mcp.tool()
@_explains
def add_category(name: str, questions: list[str], blurb: str = "") -> dict:
    """Add a category of the user's own: a name plus one or more yes/no questions, e.g.
    name="Local sourcing", questions=["Does it buy from local suppliers?"]. Returns the new category id and
    its fact ids; set a stance on those with set_stance or they stay neutral and are skipped entirely."""
    p, cid = values.add_category(load_profile(), name, questions, blurb)
    cat = next(c for c in p["custom_categories"] if c["id"] == cid)
    return _saved_profile(p, category=cid, name=cat["name"],
                          facts=[{"id": f["id"], "q": f["q"]} for f in cat["facts"]],
                          note="facts start at stance 0 (neutral); call set_stance to make them count")


@mcp.tool()
@_explains
def remove_category(category: str) -> dict:
    """Delete one of the user's own categories (built-in categories cannot be deleted — set their care to 0).
    Removing it also drops the care levels, stances and deal-breakers that pointed at its facts."""
    p = values.remove_category(load_profile(), category)
    return _saved_profile(p, removed=str(category).strip())


@mcp.tool()
@_explains
def add_question(question: str, stance: int = -1, deal_breaker: bool = False) -> dict:
    """Add a free-form yes/no question asked of every check, outside any category, e.g.
    "Does it use forced arbitration?". stance: -1 = the user wants it NOT to be true, +1 = wants it true.
    deal_breaker=True caps the verdict when it comes back yes."""
    p = values.add_question(load_profile(), question, stance, deal_breaker)
    return _saved_profile(p, question=str(question).strip(), custom_questions=p["custom_questions"])


@mcp.tool()
@_explains
def remove_question(question: str) -> dict:
    """Remove a free-form question by its text (or a distinctive part of it)."""
    p = values.remove_question(load_profile(), question)
    return _saved_profile(p, removed=str(question).strip(), custom_questions=p["custom_questions"])


@mcp.tool()
@_explains
def apply_preset(preset: str, remove: bool = False) -> dict:
    """Apply a named starting point for what the user cares about (one call sets care levels and stances),
    or undo it with remove=True. The available names are in show_config.presets_available."""
    p = values.use_preset(load_profile(), preset, remove)
    return _saved_profile(p, preset=str(preset).strip(), applied=p["presets"])


# ------------------------------------------------------------------ editing sources and AI


@mcp.tool()
@_explains
def configure_sources(add: list[str] | None = None, remove: list[str] | None = None,
                      disable: list[str] | None = None, enable: list[str] | None = None,
                      mode: str = "") -> dict:
    """Manage which sites are cited. add/remove: the user's own list (bare domains; a pasted URL is
    normalised). disable/enable: switch individual curated sites off or back on without deleting them.
    mode: curated (default) | custom (only the user's list) | open (the whole web; forum posts stay
    unverified and never scored). Every argument is optional; only what you pass changes."""
    cur = load_config()
    s = cur["sources"]
    add_n = [normalise_domain(d) for d in (add or []) if str(d).strip()]
    rem_n = {normalise_domain(d) for d in (remove or []) if str(d).strip()}
    dis_n = [normalise_domain(d) for d in (disable or []) if str(d).strip()]
    en_n = {normalise_domain(d) for d in (enable or []) if str(d).strip()}

    sites = [d for d in s.get("custom_sites", []) if d not in rem_n]
    sites += [d for d in add_n if d not in sites]
    off = [d for d in s.get("disabled_sites", []) if d not in en_n]
    off += [d for d in dis_n if d not in off]

    new: dict = {"sources": {"custom_sites": sites, "disabled_sites": off}}
    if mode:
        new["sources"]["mode"] = mode
    cfg = merge_config(cur, new)
    return _saved_config(cfg, custom_sites=cfg["sources"]["custom_sites"],
                         disabled_sites=cfg["sources"]["disabled_sites"], mode=cfg["sources"]["mode"])


@mcp.tool()
@_explains
def set_llm(provider: str, model: str, base_url: str = "", api_key_env: str = "") -> dict:
    """Point the checking AI somewhere else: provider ollama | openai | anthropic (openai also covers
    OpenRouter, LM Studio, vLLM and any OpenAI-compatible endpoint), model name, and base_url for a
    non-default endpoint. api_key_env names an ENVIRONMENT VARIABLE holding the key — never pass a key
    itself; leave it blank to keep whatever is stored."""
    new: dict = {"llm": {"provider": provider, "model": model}}
    if base_url:
        new["llm"]["base_url"] = base_url
    if api_key_env:
        new["llm"]["api_key_env"] = api_key_env
    cfg = merge_config(load_config(), new)
    return _saved_config(cfg)


def run():
    mcp.run("stdio")
