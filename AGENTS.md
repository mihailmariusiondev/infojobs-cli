# infojobs-cli
InfoJobs candidate CLI over plain HTTP, signing itself in: search, applications, CV and profile reads, plus explicit write commands.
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
- `uv`, Python >=3.11.5. Sign-in is automatic with `INFOJOBS_EMAIL` / `INFOJOBS_PASSWORD` (or `INFOJOBS_<PROFILE>_...` with `INFOJOBS_PROFILE`) from the environment; no browser. Tests fake the socket layer (and a fake Chrome for the legacy transport).

## Gotchas
- The CLI is the root file `infojobs`; `transport.py`, `pages.py`, `read_schema.py`, `selftest.py` are mapped into the wheel by `pyproject.toml`.
- `transport.py` holds the HTTP transport (default; cookie jar `${XDG_DATA_HOME}/infojobs-cli/cookies[-profile].json`, bot-wall token `wall.json`, `password_login`) and the legacy Chrome CDP code behind `INFOJOBS_TRANSPORT=chrome` (to be deleted).
- Settings `INFOJOBS_CDP_PORT` (Chrome DevTools port), `INFOJOBS_READ_INTERVAL`, `INFOJOBS_CDP_LOCK`: environment first, then `${XDG_CONFIG_HOME:-~/.config}/infojobs-cli/config`. Saved forms go to `${XDG_STATE_HOME:-~/.local/state}/infojobs-cli`.
- Only `apply --send` and CV/profile `--commit` write; every other write command previews. Keep the JSON envelope stable; writes are tested through the recorded socket layer, and live only on a test profile (`INFOJOBS_PROFILE=TEST_A`).
- `doctor --live` and `--live-form` read the real site: manual only. The bot wall (`bot_wall`) needs a `reese84` token imported with `auth wall`; never solve it with a browser.
