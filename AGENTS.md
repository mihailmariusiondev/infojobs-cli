# infojobs-cli
InfoJobs candidate CLI through the user's signed-in Chrome: search, applications, CV and profile reads, plus explicit write commands.
Skill: `skill/SKILL.md`

## Commands
| Task | Command |
|------|---------|
| Test | `uv sync --locked --python 3.12 && uv run --locked pytest` |
| Test one | `uv run --locked pytest tests/test_cli.py -k <name>` |
| Offline contract checks | `scripts/check` |
| README command table | `uv run --locked python scripts/command-inventory.py --write` (`--check` is what CI runs) |
| Build | `uv build --wheel` |

## Runtime
- `uv`, Python >=3.11.5. Real use needs Chrome with remote debugging and an InfoJobs session; tests use a fake Chrome.

## Gotchas
- The CLI is the root file `infojobs`; `transport.py`, `pages.py`, `read_schema.py`, `selftest.py` are mapped into the wheel by `pyproject.toml`.
- Settings `INFOJOBS_CDP_PORT` (Chrome DevTools port), `INFOJOBS_READ_INTERVAL`, `INFOJOBS_CDP_LOCK`: environment first, then `${XDG_CONFIG_HOME:-~/.config}/infojobs-cli/config`. Saved forms go to `${XDG_STATE_HOME:-~/.local/state}/infojobs-cli`.
- Only `apply --send` and CV/profile `--commit` write; every other write command previews. Keep the JSON envelope stable and test writes only through the fake Chrome.
- `doctor --live` and `--live-form` use the real Chrome session: manual only.
