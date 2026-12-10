# plainsight

tool designed to check a **company, product, service or place, or person** against what *you* care about, and see the sources.

You choose your values; custom or within these categories: privacy, security, consumer rights, human rights, animal rights, environment, politics, religion/diet, AI usage, employee treatment, parental/child-friendliness. you can also select deal-breakers or custom instructions. These perameters are then sent through an ai (local, api, or mcp) which scrapes your selected sources and grades the service.

Runs on your own computer (Linux and Windows, at least for now). no accounts required.

## Principles

1. **Every answer cites a quote and a link.** Quotes the model produces are checked against the
   source text; anything that isn't really there is discarded.
2. **Source modes**
   - `curated` (default): vetted sources only: regulators, certifiers, encyclopedias, rating projects,
     established newsrooms, plus the subject's own legal documents.
   - `custom`: only sites you list (optionally plus curated).
   - `open`: search the whole web. Forum/social-media posts are shown as *UNVERIFIED reports* and are
     **never counted in the score**.
3. **Company claims are labeled as claims.** "We don't test on animals" on a brand's own site is "company
   says" and counts for less than a certifier's listing. If a vetted source contradicts the company, the fact
   is marked *disputed*.
4. **Unknowns do not affect score** when unable to find evidence, score will say "unknown" rather than giving an inaccurate score.
5. **Scoring is arithmetic**, not model opinion: see `src/plainsight/scoring.py`.

## Status

- Early. Working: 11 categories / 90 fact questions, values profile with reversible presets, pluggable AI
(Ollama / OpenAI-compatible / Anthropic), source tiers and a switchable curated list, connectors (Wikipedia, Wikidata,
ToS;DR, Consumer Rights Wiki, OpenStreetMap, Open Food Facts, official sites), a second-pass quote checker,
alternatives suggestions, local web UI (`plainsight serve`), CLI, MCP server.
- Not yet: packaged Windows/Linux builds, checking people/custom categories, self hosting tools like docker integration, more connectors (campaign-finance, SEC filings, EPA enforcement, certifier lists).

## Install

Download the app for your system from the project's Releases page (Linux and Windows builds are produced by
`.github/workflows/build.yml`). Run it; it opens in your browser at http://127.0.0.1:8777. Nothing is installed and
nothing leaves your computer except the requests to the public sources you enable and, if you choose one, your AI provider.

**From source** (needs Python 3.11+):

    pip install -e .
    plainsight            # opens the app (same as `plainsight serve`)

**Build the single-file app yourself:** `pip install pyinstaller && python packaging/build.py` (output in `dist/`).

## Quick start

    uv venv && uv pip install -e .
    plainsight doctor                       # tests your AI connection
    plainsight profile presets
    plainsight profile add-preset vegan halal
    plainsight check "Example Co" --site example.com
    plainsight check "Some Diner" --kind place --near "Salt Lake City, UT"

## Choosing your AI

    plainsight config set llm.provider ollama      # default; local, free
    plainsight config set llm.model qwen3:8b-q4_K_M

    plainsight config set llm.provider openai      # OpenAI, OpenRouter, Groq, LM Studio, vLLM ...
    plainsight config set llm.base_url https://openrouter.ai/api/v1
    plainsight config set llm.model anthropic/claude-sonnet-4.5
    plainsight config set llm.api_key_env OPENROUTER_API_KEY    

    plainsight config set llm.provider anthropic

Keys can also be stored in `config.toml`

## MCP

    plainsight mcp        # stdio MCP server: tools check_subject, list_categories, show_profile

## Disclaimer

plainsight is a research aid. Results are produced by an AI model reading third-party public sources and can be
wrong, outdated or incomplete, especially if running through a small or local model. They are not statements of fact by the authors, and nothing stated by the ai is legal, financial or medical advice. Names of companies, products and sources shown at run time belong to their respective owners and appear only to identify them; no affiliation or endorsement is implied. Use of third-party sites is subject to their own terms.

## AI usage

As i wish to be transparent, i should mention how *this was vibecoded* and made using the assistance of ai (you're on github, what did you expect? the future is now, old man). Use at your own digression, although i very much doubt that this could do much damage to your computer even if the ai DID make a mistake. I have been getting into coding myself, so my goal for any future updates is to code them myself. (which is scarier than trusting ai's code nowadays) Thus, any feedback is greatly appreciated.
