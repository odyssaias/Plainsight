# plainsight

Check a **company, product, service or place** against what *you* care about, and see the sources.

You choose the categories (privacy, security, consumer rights, human rights, animal rights, environment,
politics, religion/diet, AI usage, employee treatment, parental/child-friendliness), set your own
stances, deal-breakers and free-text instructions, and bring your own AI: a local model (Ollama, LM Studio,
llama.cpp), any OpenAI-compatible API key, Anthropic, or MCP.

Runs on your own computer (Linux and Windows, at least for now). no accounts required.

## Principles

1. **Facts are neutral; values are yours.** The app extracts checkable facts ("does it test on animals?",
   "do its donations go mostly to party X?"). *Your profile* decides whether a fact is good, bad or irrelevant.
   The app never decides whether a company is "moral."
2. **Every answer cites a verbatim quote and a link.** Quotes the model produces are checked against the
   source text; anything that isn't really there is discarded.
3. **Source modes keep rumor out of the score.**
   - `curated` (default): vetted sources only: regulators, certifiers, encyclopedias, rating projects,
     established newsrooms, plus the subject's own legal documents.
   - `custom`: only sites you list (optionally plus curated).
   - `open`: search the whole web. Forum/social-media posts are shown as *UNVERIFIED reports* and are
     **never counted in the score**.
4. **Company claims are labeled as claims.** "We don't test on animals" on a brand's own site is "company
   says" and counts for less than a certifier's listing. If a vetted source contradicts the company, the fact
   is marked *disputed*, not guessed.
5. **Unknown stays unknown.** No evidence is not good news and not bad news; it lowers coverage, not the score.
6. **Scoring is plain arithmetic**, not model opinion: see `src/plainsight/scoring.py`.

## Status

Early. Working: 11 categories / 90 fact questions, values profile with reversible presets, pluggable AI
(Ollama / OpenAI-compatible / Anthropic), source tiers and a switchable curated list, connectors (Wikipedia, Wikidata,
ToS;DR, Consumer Rights Wiki, OpenStreetMap, Open Food Facts, official sites), a second-pass quote checker,
alternatives suggestions, local web UI (`plainsight serve`), CLI, MCP server.
Not yet: packaged Windows/Linux builds, more connectors (campaign-finance, SEC filings, EPA enforcement, certifier lists).

## Install

**Download** the app for your system from the project's Releases page (Linux and Windows builds are produced by
`.github/workflows/build.yml`). Run it; it opens in your browser at http://127.0.0.1:8777. Nothing is installed and
nothing leaves your computer except the requests to the public sources you enable and, if you choose one, your AI provider.

**From source** (needs Python 3.11+):

    pip install -e .
    plainsight            # opens the app (same as `plainsight serve`)

**Build the single-file app yourself:** `pip install pyinstaller && python packaging/build.py` (output in `dist/`).

On first run the app tells you if no AI is set up. A local model (Ollama) is free; otherwise add an API key under Settings.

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
    plainsight config set llm.api_key_env OPENROUTER_API_KEY    # preferred: key stays in your environment

    plainsight config set llm.provider anthropic

Keys can also be stored in `config.toml` (file permissions are restricted to your user).

## MCP

    plainsight mcp        # stdio MCP server: tools check_subject, list_categories, show_profile

## Disclaimer

plainsight is a research aid. Results are produced by an AI model reading third-party public sources and can be
wrong, outdated or incomplete, especially if running through a small or local model. They are not statements of fact by the authors, and nothing here is legal,
financial or medical advice. Verify anything that matters using the linked sources. Names of companies, products
and sources shown at run time belong to their respective owners and appear only to identify them; no affiliation
or endorsement is implied. Use of third-party sites is subject to their own terms.

## Making a release (maintainers)

1. Edit `__version__` in `src/plainsight/__init__.py` (e.g. `0.2.0`) and commit.
2. `git tag v0.2.0 && git push && git push origin v0.2.0`
3. GitHub Actions tests, builds the Linux and Windows apps, and publishes them on the repo's **Releases** page.
   The tag must match the version in step 1 or the build stops.
