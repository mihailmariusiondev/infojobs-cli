# InfoJobs CLI

Command-line client for InfoJobs candidate reads and explicit application and CV actions through the user's signed-in Chrome.

- `infojobs` contains the CLI and command dispatch. `transport.py` handles Chrome and HTTP. `pages.py` parses HTML. `read_schema.py` and `selftest.py` check response contracts.
- `endpoints.json` describes the routes. `fixtures/` contains synthetic examples. `tests/` uses a fake Chrome with sockets disabled.
- Use `uv sync --locked` to install development dependencies and `uv run --locked pytest` for offline tests. Build a wheel with `uv build --wheel`.
- After changing CLI help, run `uv run --locked --python 3.12 python scripts/command-inventory.py --write`. Run the same script with `--check` to check the README.
- Keep the JSON envelope and explicit write flags compatible. Test writes through the fake Chrome only.
- Never commit personal data. Keep configuration in `${XDG_CONFIG_HOME:-~/.config}/infojobs-cli/config` or environment variables. Keep browser sessions and saved forms local.
