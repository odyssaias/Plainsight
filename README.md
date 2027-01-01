# plainsight

Check a **company, product, service, place, or person** against what *you* care about, and see the sources.

You choose the values, either from the built-in categories (privacy, security, consumer rights, human rights, animal
rights, environment, politics, religion/diet, AI usage, employee treatment, parental/child-friendliness), or from **categories and questions of your own**. You can mark deal-breakers and add free-text instructions. A local or remote AI reads the sources you allow, a second pass double-checks every quote, and the fit score is plain arithmetic over the evidence that survived, not the model's opinion.


Runs on your own computer (Linux, Windows, or your own server). No accounts, no telemetry; does not even connect to the internet besides sources and AI provider.

Plainsight was created when I was attempting to de-Google my life, and was trying to find a replacement to Google Maps. I had heard of Waze and how highly everyone spoke of it, and found it to be an amazing product, so I continued to use it. About a month later I discovered Waze was bought by Google around 5 years ago, which led me to want to create a privacy policy reader; and I just kept having ideas of what to add to it until it became Plainsight. This project was inspired by the great work done by the following people:
- Louis Rossmann (tech YouTuber who covers consumer rights)
- Privacy Policies Explained (YouTuber who reads privacy policies)

Plainsight is designed not to make money or spread my image, but because I genuinely wanted to create something which might help people.

## Principles

1. **Every answer cites a quote and a link.** Quotes the model produces are checked against the source text; anything
   that isn't really there is discarded.
2. **Source modes**
   - `curated` (default): vetted sources only: regulators, certifiers, encyclopedias, rating projects, established
     newsrooms, plus the subject's own legal documents.
   - `custom`: only sites you list (optionally plus curated).
   - `open`: search the whole web. Forum/social-media posts are shown as *UNVERIFIED reports* and are **never counted
     in the score**.
3. **Company claims are labeled as claims.** "We don't test on animals" on a brand's own site is "company says" and
   counts for less than a certifier's listing. If a vetted source contradicts the company, the fact is marked
   *disputed*.
4. **Unknowns do not affect the score.** If there is no evidence, the answer stays unknown and lowers coverage, not the
   fit score.
5. **Scoring is arithmetic**, not model opinion: see `src/plainsight/scoring.py`.
6. **Local**: Besides scraping sources and connecting to your ai of choice, nothing leaves your computer.

## Example
To show how Plainsight works in practice, I ran `v0.2.0` against two laptop makers—**Framework** and **Dell**—using the exact same values profile and `open` search mode (run with Ollama qwen3:8b-q4_K_m).

### Framework (`69/100`)

Because Framework is a much smaller company, Plainsight found fewer public records overall and left several questions as `unknown` rather than guessing. It scored well on the evidence that was found, until one of my deal-breakers triggered: *"Has it suffered a publicly reported data breach in the last 5 years?"* (due to Framework's reported third-party data breaches), which brought its score down to **69/100**.

<img width="300" alt="Framework Plainsight results part 1" src="https://github.com/user-attachments/assets/104e434c-792a-4f65-93f1-19c8d705e7e9" />
<img width="300" alt="Framework Plainsight results part 2" src="https://github.com/user-attachments/assets/f13387a6-b777-4792-b602-cbbdb819d0d7" />
<img width="300" alt="Framework Plainsight results part 3" src="https://github.com/user-attachments/assets/bf7d41fe-d560-4343-a66b-734c81efd47f" />

### Dell (`45/100`)

Dell has a much larger public footprint across regulatory filings, news, and consumer databases. It scored poorly across most of the categories in my profile, resulting in an overall score of **45/100**.

<img width="300" alt="Dell Plainsight results part 1" src="https://github.com/user-attachments/assets/addfea35-fdb3-4170-a118-90d7bc613ca9" />
<img width="300" alt="Dell Plainsight results part 2" src="https://github.com/user-attachments/assets/93349ad1-c667-45ed-87d4-50b2c7801bc6" />

> **Disclaimer:** Neither I nor Plainsight is affiliated with Framework or Dell. These scores reflect one specific user values profile run against public sources at a point in time, not an objective ranking or personal endorsement.
## Status

Version 0.2.0. Working:

- 12 categories / 96 neutral fact questions, plus your own categories* with your own questions.
- People*: politicians, executives and other public figures (Wikipedia/Wikidata plus FEC campaign-finance records).
- Values profile with reversible presets, deal-breakers and free-text instructions.
- Pluggable AI: Ollama, any OpenAI-compatible endpoint (OpenRouter, Groq, LM Studio, vLLM...), Anthropic, or MCP.
- A second-pass quote checker that re-reads each quote in context and can flip, downgrade or reject it.
- Source tiers, a switchable curated list, and alternatives suggestions.
- Local web UI (`plainsight serve`), CLI, and an MCP server.
- Packaged builds*: Linux tarball (binary + `.desktop` file) and Windows `.exe`, built and smoke-tested by CI and
  published on the Releases page.
- Self-hosting*: a Dockerfile and `compose.yaml`, with a health endpoint for orchestrators.

- (*) indicates added in 0.2.0

### Connectors (structured data, no AI reading)

| Source | What it answers | Notes |
|---|---|---|
| Wikipedia / Wikidata | Identity, ownership, official site, CIK, person's offices, party, convictions | Wikidata is volunteer-edited; only positive claims are reported |
| FEC (OpenFEC) | Party split of a company's PAC giving; a person's itemized individual contributions | Needs a free api.data.gov key for reliable use; the shared demo key runs out |
| EPA ECHO | Environmental enforcement records and penalties | Matches facilities whose registered name begins with the subject; an undercount by design |
| SEC EDGAR | Disclosed CEO-to-median pay ratio; registered-filer record | Pay ratio requires a contact email in Settings; registration is not proof of public trading |
| ENERGY STAR | Certified product models under a brand | Covers only ENERGY STAR product categories |
| Open Food Facts / Open Beauty Facts | Certification labels: organic, Fairtrade, FSC, halal, kosher, vegan, cruelty-free | Contributor-entered labels, not verified with the certifier |
| ToS;DR, Consumer Rights Wiki, OpenStreetMap | Terms/privacy points, consumer incidents, place tags | Read as documents; the usual quote check applies |
| The subject's own site | Privacy policy, terms, topic pages (sustainability, careers, menu...) | Labelled "company says", never treated as independent proof |

### Limits

- Sources and search are English-first. A subject documented mainly in another language will have thin coverage.
- Some certifier directories (for example B Lab's B Corp directory) serve bot challenges to scripts, so they are not
  queried directly. Certifier coverage comes from label databases and public certification datasets instead.
- FEC individual contributions are itemized federal contributions (generally $200+) reported under an exact name. If
  several people share a name, their giving is combined; the note in the report says so.
- The app binds `127.0.0.1` only by design. Self-hosting therefore uses host networking plus a proxy you control; see
  [Self-hosting](#self-hosting).

## Install

**Download** the app for your system from the project's [Releases](../../releases) page:

- Linux: `plainsight-linux-x64.tar.gz` (single-file binary + `plainsight.desktop`). Extract, run `./plainsight`.
- Windows: `plainsight-windows-x64.exe`. Run it; SmartScreen may ask you to confirm an unsigned app.

It opens in your browser at <http://127.0.0.1:8777>. Nothing is installed and nothing leaves your computer except the
requests to the public sources you enable and, if you choose one, your AI provider.

**From source** (needs Python 3.11+):

    pip install -e .
    plainsight            # opens the app (same as `plainsight serve`)

**Build the single-file app yourself:** `pip install -e . pyinstaller && python packaging/build.py` (output in `dist/`).

## Quick start

    uv venv && uv pip install -e .
    plainsight doctor                       # tests your AI connection
    plainsight profile presets
    plainsight profile add-preset vegan halal
    plainsight check "Example Co" --site example.com
    plainsight check "Some Diner" --kind place --near "Salt Lake City, UT"
    plainsight check "Alexandria Ocasio-Cortez" --kind person

## Choosing your AI

    plainsight config set llm.provider ollama      # default; local, free
    plainsight config set llm.model qwen3:8b-q4_K_M

    plainsight config set llm.provider openai      # OpenAI, OpenRouter, Groq, LM Studio, vLLM ...
    plainsight config set llm.base_url https://openrouter.ai/api/v1
    plainsight config set llm.model anthropic/claude-sonnet-4.5
    plainsight config set llm.api_key_env OPENROUTER_API_KEY    # preferred: key stays in your environment

    plainsight config set llm.provider anthropic

Keys can also be stored in `config.toml` (the file is created with permissions restricted to your user).

## Exporting a result

Every result has an export row above it (and each History row has its own download buttons):

- **PDF** — a printable report: score, verdict, every question with its answer, the quotes, and the links.
- **Text** (`.txt`) — the same content, wrapped for reading in a terminal or pasting into a message.
- **Markdown** (`.md`) — headings, lists and markdown links, ready for a wiki, issue or blog post.

The files are produced locally by `plainsight/export.py`; the PDF uses the standard Helvetica
fonts and needs no extra dependency. Nothing is uploaded anywhere — the export is just the report
already on your screen, written to `~/Downloads` (or wherever your browser puts downloads).

From the API: `GET /api/export?id=<history-id>&fmt=pdf|txt|md` (loopback only, History ids only).

## Your own questions and categories

- **Questions** (`My values → Your own questions`, or `plainsight profile ask "..."`): free-form yes/no checks. They
  run against the documents gathered for the whole check.
- **Categories** (`My values → Your own categories`, or the CLI): a named group of your questions, read and scored
  exactly like a built-in category.

      plainsight profile add-category "Local sourcing" \
        "Does it source ingredients locally?" \
        "Does it publish its suppliers?"

  This stores the category in `profile.toml`; the UI lists it with a care slider, avoid/don't care/want toggles and
  deal-breaker flags. Remove it with `plainsight profile remove-category local_sourcing`.

The full shape, if you'd rather edit the file:

    [[custom_categories]]
    id = "local_sourcing"
    name = "Local sourcing"
    blurb = "Where the ingredients come from"
    search_terms = "local sourcing suppliers farms"
    link_keywords = ["local", "sourcing", "supplier"]
    [[custom_categories.facts]]
    id = "custom.local_sourcing.q1"
    q = "Does it source ingredients locally?"
    applies = ["company", "product", "place"]
    default = 0            # 0 = don't care, -1 = avoid, +1 = want; the UI can change it
    hint = ""

## MCP

    plainsight mcp        # stdio MCP server

Reading: `check_subject`, `list_categories`, `show_profile`, `show_config`.

Changing what the user cares about — the same profile and settings the web UI edits:

| tool | what it does |
|---|---|
| `set_care` | care about a category: 0 (not at all) .. 5 (central) |
| `set_stance` | which way one fact counts: -1 avoid, 0 ignore, +1 prefer |
| `set_deal_breaker` | a fact that caps the verdict and weighs 3x |
| `add_category` / `remove_category` | the user's own categories and their yes/no questions |
| `add_question` / `remove_question` | free-form questions asked of every check |
| `apply_preset` | apply (or undo) a named starting point, e.g. `privacy_first`, `vegan`, `no_ai` |
| `configure_sources` | add/remove own sites, disable/enable curated ones, set `curated`/`custom`/`open` |
| `set_llm` | provider, model, base URL; API keys by environment variable name, never values |

`check_subject` accepts `kind: company | product | service | place | person`. Every write returns the profile or
settings that were actually saved (the normaliser drops ids that do not exist, so read the answer rather than
assuming the edit landed), and a refused edit comes back as an error that names the valid ids.

## More than one person

One install can hold several people's values. The owner keeps the original `profile.toml` and
`history/`; everybody else gets `users/<slug>/profile.toml` and `history/<slug>/`, while
`config.toml` (the AI, sources and API keys) stays shared so a guest cannot re-point the app or
burn through a key.

    plainsight user add "Sam" sam@example.com     # login, peer hostname or 100.x address
    plainsight user list                          # devices, and whether detection can work
    plainsight user device sam add 100.101.102.103
    plainsight user rename sam "Sam Rivera"
    plainsight user remove sam                    # keeps the history unless you delete it
    plainsight profile show --user sam             # any profile command takes --user

Which person a request is, in order: the `ps_user` cookie (only honoured for a device that
resolves to the owner, or for the person already detected, so a guest cannot read somebody
else's values by editing a cookie) -> the device it came from -> the owner. Detection maps
`X-Forwarded-For` (Tailscale Serve overwrites it, so it cannot be forged) through
`tailscale status --json` to a login/hostname; set `PLAINSIGHT_TAILSCALE` if the binary is not
on `PATH`. A guest who joined your tailnet by *device sharing* hides their identity — tailscale
reports only an address — so map their `100.x` address (and its IPv6 twin) instead.

The header shows a picker whenever more than one person exists: it is enabled on the owner's
devices and disabled for everybody else, who simply get their own values.

## Self-hosting

The app deliberately binds only `127.0.0.1`. To run it on a home server, build the image and use host networking so
the app keeps its loopback bind, then publish it through a proxy that handles TLS and authentication:

    mkdir -p data/config data/history          # the container runs as UID 1000
    docker compose up -d --build
    docker compose logs -f
    curl -s http://127.0.0.1:8777/api/health           # {"ok": true, "version": "0.2.0", ...}

    # Example: expose it on your tailnet only, on port 8446
    tailscale serve --bg --https=8446 http://127.0.0.1:8777

Set `PLAINSIGHT_ALLOWED_HOSTS` to the hostname the proxy forwards (both `host:port` and bare `host`, comma-separated),
otherwise the DNS-rebinding guard answers 403. In compose:

    environment:
      PLAINSIGHT_ALLOWED_HOSTS: "myserver.example.ts.net:8446,myserver.example.ts.net"

Config and history live in the mounted volumes (`./data/config`, `./data/history`); back those up and you have
everything. To upgrade, `docker compose up -d --build`. The image runs as UID 1000, so the mounted directories must be
writable by that user.

**Do not expose the container directly to the internet.** Its protection (Host/Origin checks, no CORS, CSP) assumes a
trusted proxy in front; see [SECURITY.md](SECURITY.md).

## Development

    uv venv --python 3.12 && uv pip install -e ".[dev]"
    .venv/bin/python -m pytest -q          # 100 tests, no network
    python packaging/build.py              # single-file build
    docker compose build                   # container build

Layout: `pipeline.py` orchestrates gather → extract → verify → score; `sources/` holds search, official-site and
registry connectors; `data/categories/*.toml` and `data/presets/presets.toml` are the catalog; `ui/` is the web page.
When adding a connector, follow the rules in `sources/registries.py`: report only what the record shows, put method and
limits in the note, and never turn "not found" into "no". When tightening the checker prompt, bump `PROMPT_VERSION` in
`verify.py` (the verdict cache is keyed on it).

## Making a release (maintainers)

1. Edit `__version__` in `src/plainsight/__init__.py` (e.g. `0.2.1`) and commit.
2. `git tag v0.2.1 && git push && git push origin v0.2.1`
3. GitHub Actions runs the tests, builds the Linux and Windows apps, builds the Docker image, smoke-tests both, and
   publishes the downloads on the repo's **Releases** page. The tag must match the version in step 1 or the build stops.

## Disclaimer

plainsight is a research aid. Results are produced by an AI model reading third-party public sources and can be wrong,
outdated or incomplete, especially when running through a small or local model. They are not statements of fact by the
authors, and nothing stated by the AI is legal, financial or medical advice. Verify anything that matters using the
linked sources. Names of companies, products and sources shown at run time, within the code, or in the README.MD within this repository belong to their respective owners and
appear only to identify them; no affiliation or endorsement is implied. Use of third-party sites is subject to their
own terms.

## AI usage

As I wish to be transparent, I should mention that *this was vibecoded* and made with the assistance of AI, although I designed all of it. (You're on
GitHub, what did you expect? the future is now, old man). Use at your own discretion, although I very much doubt this
could do much damage to your computer even if the AI *did* make a mistake. I have been getting into coding myself, so
my goal for future updates is to write them myself (which is scarier than trusting AI's code nowadays). Feedback and
pull requests are very welcome.
