"""Expose plainsight to MCP clients (any MCP-compatible client) over stdio."""
from __future__ import annotations

import functools
from typing import Any, TypedDict

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import __version__, catalog, render
from . import profile as values
from .config import (load_config, load_profile, mask_config, merge_config, normalise_domain, save_config,
                     save_profile)
from .llm import LLMError
from .models import Subject
from .pipeline import check as run_check


# ------------------------------------------------------------------ result shapes
#
# Declared so tools/list carries a real outputSchema instead of null: an agent can then see the
# shape of a profile or of the settings before spending a call on them. Keys are all optional
# (total=False) because each edit returns only its own field alongside the profile.


class Profile(TypedDict, total=False):
    care: dict[str, int]                    # category id -> 0..5 (missing = 3)
    stances: dict[str, int]                 # fact id -> -1 avoid | 0 ignore | +1 prefer
    deal_breakers: list[str]                # fact ids that cap the verdict
    custom_questions: list[dict[str, Any]]  # [{q, stance, deal_breaker}]
    custom_categories: list[dict[str, Any]]  # [{id, name, blurb, search_terms, link_keywords, facts}]
    instructions: str                       # free text used when writing the summary
    presets: list[str]
    preset_log: dict[str, Any]


class Settings(TypedDict, total=False):
    llm: dict[str, Any]                     # provider, model, base_url, api_key_env, api_key_set
    verify: dict[str, Any]                  # the second (quote-checking) model
    sources: dict[str, Any]                 # mode, custom_sites, disabled_sites, search_provider, ...
    alternatives: dict[str, Any]
    curated_sites: dict[str, list[str]]     # scored_tiers / community_unverified
    presets_available: list[str]


class SavedProfile(TypedDict, total=False):
    saved: bool
    profile: Profile
    category: str
    care: int
    fact: str
    stance: int
    deal_breaker: bool
    name: str
    facts: list[dict[str, Any]]
    note: str
    removed: str
    question: str
    custom_questions: list[dict[str, Any]]
    preset: str
    applied: list[str]


class SavedSettings(TypedDict, total=False):
    saved: bool
    llm: dict[str, Any]
    sources: dict[str, Any]
    custom_sites: list[str]
    disabled_sites: list[str]
    mode: str


READ = ToolAnnotations(read_only_hint=True, idempotent_hint=True)
# a check goes out to the open web and costs model time, so not idempotent, not cheap to repeat
CHECK = ToolAnnotations(read_only_hint=True, idempotent_hint=False, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True)
ADD = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False)
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True)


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


@mcp.tool(annotations=CHECK)
@_explains
def check_subject(name: str, kind: str = "company", site: str = "", near: str = "", source_mode: str = "") -> str:
    """Check one subject against the user's saved values profile and return the report as text: score and
    verdict, a per-category breakdown, and every quote it relied on with its source, tier and whether the
    second pass confirmed it. Slow (tens of seconds to a few minutes) because it gathers evidence from the
    web and makes two model passes; it does not change any saved data.
    kind: company | product | service | place | person. site: official domain if known (auto-detected if
    omitted). near: city, for places. source_mode: curated (default, vetted sources) | custom (the user's
    own list) | open (the whole web; forum posts stay unverified and never scored).
    Use show_profile first if you need to know what it will judge; use list_categories to see what can be
    judged at all."""
    cfg = load_config()
    if source_mode:
        cfg["sources"]["mode"] = source_mode
    rep = run_check(Subject(name, kind, site, near), cfg, log=lambda m: None)
    return render.text(rep)


@mcp.tool(annotations=READ)
@_explains
def list_categories() -> str:
    """List the catalog of values categories with their neutral yes/no fact questions, one category per
    block: `category_id: Name - blurb`, then `    fact_id: question` lines. Includes the user's own
    categories, marked with ids starting `custom.`. Two or three KB of text.
    Use it to find the exact ids that set_care (category ids) and set_stance / set_deal_breaker (fact ids)
    accept, and to see what a custom category already covers. It reads the catalog, not the user's answers:
    use show_profile for the current care levels and stances."""
    cats = catalog.effective_categories(load_profile())
    return "\n".join(f"{c.id}: {c.name} - {c.blurb}\n" + "\n".join(f"    {f.id}: {f.q}" for f in c.facts)
                     for c in cats.values())


@mcp.tool(annotations=READ, structured_output=True)
@_explains
def show_profile() -> Profile:
    """Return the user's saved values profile as JSON — exactly the data set_care, set_stance,
    set_deal_breaker, add_category, add_question and apply_preset write. A few KB.
    Shape: care {category id: 0-5}, stances {fact id: -1|0|1}, deal_breakers [fact id],
    custom_questions [{q, stance, deal_breaker}], custom_categories [{id, name, blurb, facts}],
    instructions (free text appended to the summary prompt), presets [{applied names}], preset_log.
    Use it before editing so you know what is already set, and to explain a verdict ("privacy is care 5,
    but no stances are set, so nothing about privacy was scored"). You rarely need it after an edit:
    every write tool returns the saved profile. For the catalog of possible answers use list_categories;
    for what a check will actually search use show_config."""
    return values.clean_profile(load_profile())


@mcp.tool(annotations=READ, structured_output=True)
@_explains
def show_config() -> Settings:
    """Return the settings the next check will use, with every secret masked (a `<key>_set` flag says
    whether one is stored; no key value is ever returned). Shape: llm {provider, model, base_url,
    api_key_env, api_key, api_key_set}, verify {enabled, provider, model, concurrency}, sources {mode,
    custom_sites, disabled_sites, search_provider, max_docs_per_category, contact_email, ...},
    alternatives, curated_sites {scored_tiers, community_unverified}, presets_available {names
    apply_preset takes}.
    Use it before configure_sources or set_llm so an edit builds on what is there, and first when a check
    fails with a connection error: the default is provider ollama at 127.0.0.1:11434, which does not exist
    in a container. For what the user values use show_profile instead."""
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


def _saved_profile(p: dict, **changed) -> SavedProfile:
    save_profile(p)
    return {"saved": True, **changed, "profile": p}


def _saved_config(cfg: dict, **changed) -> SavedSettings:
    save_config(cfg)
    out = mask_config(cfg)
    return {"saved": True, **changed, "llm": out["llm"], "sources": out["sources"]}


@mcp.tool(annotations=WRITE, structured_output=True)
@_explains
def set_care(category: str, level: int) -> SavedProfile:
    """Set how much the user cares about one category, and return the saved profile (plus `category` and
    the new `care` value). level is 0..5: 0 drops the category from the score entirely, 3 is the default,
    5 makes it central. category is an id from list_categories, e.g. privacy, environment, human_rights.
    Use it when the user states a priority ("I care a lot about privacy"); use apply_preset when they
    describe themselves broadly, and set_stance for the individual facts once a category matters: a high
    care level with no stances still scores nothing."""
    p = values.set_care(load_profile(), category, level)
    cid = str(category).strip()
    return _saved_profile(p, category=cid, care=p["care"].get(cid))


@mcp.tool(annotations=WRITE, structured_output=True)
@_explains
def set_stance(fact: str, stance: int) -> SavedProfile:
    """Say which way one fact should count for the user, and return the saved profile (plus `fact` and the
    new `stance`). stance: -1 = its being true is bad (they avoid it), 0 = they do not mind, +1 = its being
    true is good (they prefer it). fact is a fact id from list_categories, e.g. priv.sells_data.
    This is what turns a neutral question into something the score can reward or penalise: facts default
    to 0 (neutral, never scored), so "the report does not care about privacy" usually means no stances are
    set. Use set_care for whole categories; set_deal_breaker when a single fact should cap the verdict."""
    p = values.set_stance(load_profile(), fact, stance)
    fid = str(fact).strip()
    return _saved_profile(p, fact=fid, stance=p["stances"].get(fid))


@mcp.tool(annotations=WRITE, structured_output=True)
@_explains
def set_deal_breaker(fact: str, enabled: bool = True) -> SavedProfile:
    """Mark (or unmark) one fact as a deal-breaker and return the saved profile (plus `fact` and
    `deal_breaker`). If the subject genuinely does it, the verdict is capped at "Deal-breaker" and the fact
    weighs 3x, whatever the rest of the score says. fact is a fact id from list_categories.
    Use it for a genuine non-negotiable ("I will not use a company that sells my data") and keep it short:
    every extra deal-breaker makes the score less informative. A deal-breaker also needs a stance
    (set_stance) to say whether the fact is wanted or unwanted, so set that too."""
    p = values.set_deal_breaker(load_profile(), fact, enabled)
    fid = str(fact).strip()
    return _saved_profile(p, fact=fid, deal_breaker=fid in p["deal_breakers"])


@mcp.tool(annotations=ADD, structured_output=True)
@_explains
def add_category(name: str, questions: list[str], blurb: str = "") -> SavedProfile:
    """Create a category of the user's own from a name and one or more yes/no questions, e.g.
    name="Local sourcing", questions=["Does it buy from local suppliers?"]. Returns the saved profile plus
    the new `category` id, its `name`, its `facts` [{id, q}] and a note.
    The new facts start at stance 0, so call set_stance on them or the category is skipped entirely; the
    ids are `custom.<category>.<n>`. Use it only when the built-in catalog genuinely lacks the question —
    check list_categories first, and prefer add_question for a one-off concern. Removing it later
    (remove_category) also drops every value attached to it."""
    p, cid = values.add_category(load_profile(), name, questions, blurb)
    cat = next(c for c in p["custom_categories"] if c["id"] == cid)
    return _saved_profile(p, category=cid, name=cat["name"],
                          facts=[{"id": f["id"], "q": f["q"]} for f in cat["facts"]],
                          note="facts start at stance 0 (neutral); call set_stance to make them count")


@mcp.tool(annotations=DELETE, structured_output=True)
@_explains
def remove_category(category: str) -> SavedProfile:
    """Delete one of the user's own categories and return the saved profile (plus `removed`). Its care
    level, stances and deal-breakers are dropped with it; nothing is archived, so this is destructive.
    Built-in categories cannot be deleted — set their care level to 0 with set_care instead, which keeps
    the questions but stops them affecting the score. Use list_categories or show_profile to get the id."""
    p = values.remove_category(load_profile(), category)
    return _saved_profile(p, removed=str(category).strip())


@mcp.tool(annotations=ADD, structured_output=True)
@_explains
def add_question(question: str, stance: int = -1, deal_breaker: bool = False) -> SavedProfile:
    """Add a free-form yes/no question asked of every check, outside any category, e.g. "Does it use forced
    arbitration?". Returns the saved profile (plus `question` and the full `custom_questions` list).
    stance: -1 = the user wants it NOT to be true, +1 = wants it true (there is no neutral: a free-form
    question nobody cares about is just noise). deal_breaker=True caps the verdict when it comes back true.
    At most 20 questions; a duplicate is ignored. Use it for a single concern that does not deserve a
    category; use add_category for a group of related questions."""
    p = values.add_question(load_profile(), question, stance, deal_breaker)
    return _saved_profile(p, question=str(question).strip(), custom_questions=p["custom_questions"])


@mcp.tool(annotations=DELETE, structured_output=True)
@_explains
def remove_question(question: str) -> SavedProfile:
    """Remove a free-form question by its exact text or a distinctive part of it (case and spacing are
    ignored; an ambiguous fragment is refused and the candidates are listed). Returns the saved profile
    (plus `removed` and the remaining `custom_questions`). Use it when the user withdraws a concern; it
    cannot be undone, and the question is not archived, so read show_profile first if the wording is
    uncertain. Removing a catalog fact is not possible here — set its stance to 0 instead."""
    p = values.remove_question(load_profile(), question)
    return _saved_profile(p, removed=str(question).strip(), custom_questions=p["custom_questions"])


@mcp.tool(annotations=WRITE, structured_output=True)
@_explains
def apply_preset(preset: str, remove: bool = False) -> SavedProfile:
    """Apply a named starting point in one call — care levels and stances across several categories — and
    return the saved profile (plus `preset` and the full `applied` list). remove=True undoes it, restoring
    only the values the preset set and leaving later hand edits alone. Names: eco, vegan, halal, kosher,
    labor_first, no_ai, privacy_first, parent_young_kids, values_progressive, values_traditional,
    values_anticapitalist, values_free_market (show_config.presets_available is the live list).
    Use it when the user describes themselves broadly ("I'm an environmentalist", "no AI in my tools"),
    then adjust with set_care/set_stance; use those directly for one-off changes. Re-applying a preset
    resets its own values, so the call is safe to repeat."""
    p = values.use_preset(load_profile(), preset, remove)
    return _saved_profile(p, preset=str(preset).strip(), applied=p["presets"])


# ------------------------------------------------------------------ editing sources and AI


@mcp.tool(annotations=WRITE, structured_output=True)
@_explains
def configure_sources(add: list[str] | None = None, remove: list[str] | None = None,
                      disable: list[str] | None = None, enable: list[str] | None = None,
                      mode: str = "") -> SavedSettings:
    """Manage which sites a check searches and cites, and return the saved settings (plus `custom_sites`,
    `disabled_sites`, `mode`). Every argument is optional and only what you pass changes.
    add/remove: the user's own site list, bare domains — a pasted URL is normalised to its host, so
    "https://www.example.com/x" becomes example.com. disable/enable: switch individual curated sites off
    or back on without deleting them (get the names from show_config.curated_sites). mode: curated (the
    default vetted list) | custom (only the user's own list) | open (the whole web via search, where forum
    and community posts stay unverified and are never scored).
    Use custom mode only with a non-empty list; prefer disabling one source over switching to open mode."""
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


@mcp.tool(annotations=WRITE, structured_output=True)
@_explains
def set_llm(provider: str, model: str, base_url: str = "", api_key_env: str = "") -> SavedSettings:
    """Point the checking AI at a different provider or model and return the saved settings (masked, plus
    `llm`). provider: ollama | openai | anthropic — openai also covers OpenRouter, LM Studio, vLLM and any
    OpenAI-compatible endpoint, given its base_url. model: the provider's model name. base_url: only for a
    non-default endpoint (blank keeps the stored one). api_key_env: the NAME of an environment variable
    that holds the key — never pass a key value, and a blank keeps whatever is stored.
    Use it when check_subject fails with a connection error (the default is ollama at 127.0.0.1:11434,
    which does not exist in a container) or when the user names a model. Verify with show_config; a wrong
    base_url fails on the next check, not here."""
    new: dict = {"llm": {"provider": provider, "model": model}}
    if base_url:
        new["llm"]["base_url"] = base_url
    if api_key_env:
        new["llm"]["api_key_env"] = api_key_env
    cfg = merge_config(load_config(), new)
    return _saved_config(cfg)


def run():
    mcp.run("stdio")
