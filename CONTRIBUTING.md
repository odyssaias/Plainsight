## Issues
If you find any issues in my code, please open an issue on the repository. I check issues at least once a week,
confirm that I saw new ones, and then fix them within a month or more, depending on what needs to be changed.

## Pull requests
Small, focused PRs are easiest to review. Before opening one:

    uv venv --python 3.12 && uv pip install -e ".[dev]"
    .venv/bin/python -m pytest -q

Keep the existing rules intact: the score stays arithmetic, every reported answer keeps its quote and link, and
"not found" is never turned into "no". If you change the checker prompt, bump `PROMPT_VERSION` in
`src/plainsight/verify.py` so cached verdicts are not reused.

## Development
- `src/plainsight/pipeline.py` runs gather → extract → verify → score.
- `src/plainsight/data/categories/*.toml` holds the built-in categories and questions; `data/presets/presets.toml`
  holds the presets; `data/sources/curated.toml` is the source list.
- `src/plainsight/sources/` has search, official-site fetching and the registry connectors. A new connector returns
  `Finding` objects only when the record actually supports an answer, and explains its method and limits in `note`.
- `src/plainsight/ui/` is the web page (plain HTML/CSS/JS).
- `packaging/build.py` builds the single-file app; `Dockerfile` + `compose.yaml` are the self-hosted path.

## Support
As I am only one person, and a beginner coder, any support is greatly appreciated. If you want any changes made to
the repository, please open an issue or pull request. If it is only general coding advice or something that I should
know or consider but does not need to be changed, please send me an email at Odyssaias@proton.me.

## Translations
As previously mentioned, I am only one person and I don't speak any languages other than English. If you want this
repository translated, avoid asking me: the best I could do is pass it through AI, and at that point you could just do
it yourself. Submit translations through a pull request.
