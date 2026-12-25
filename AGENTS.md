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
- `uv`, Python >=3.11.5. Sign-in is automatic with `INFOJOBS_EMAIL` / `INFOJOBS_PASSWORD` (or `INFOJOBS_<PROFILE>_...` with `INFOJOBS_PROFILE`) from the environment; no browser. Live requests are refused outside a mise install. Tests fake the socket layer (`http_send`).

## Gotchas
- The CLI is the root file `infojobs`; `transport.py`, `pages.py`, `read_schema.py`, `selftest.py` are mapped into the wheel by `pyproject.toml`.
- `transport.py` holds the HTTP transport (cookie jar `${XDG_DATA_HOME}/infojobs-cli/cookies[-profile].json`, session-cookie file `wall.json`, `password_login`); requests, Chrome-profile cookie reads, pacing and cool-down (`rate` state file) come from `cli-session`, a git dependency pinned to a commit. This repo keeps the endpoints, InfoJobs' stop-page classification and the sign-in. No browser code.
- Settings `INFOJOBS_READ_INTERVAL`, `INFOJOBS_USER_AGENT`, `INFOJOBS_CHROME_PROFILE`: environment first, then `${XDG_CONFIG_HOME:-~/.config}/infojobs-cli/config`. Saved forms go to `${XDG_STATE_HOME:-~/.local/state}/infojobs-cli`.
- Writes: `apply --send`, CV/profile `--commit` and the endpoint commands in `CONFIRMABLE` (`--confirm`; gateway writes first take the CSRF token from `/api/session/validate`); every other write previews. `--confirm` aliases `--send`/`--commit`. Keep the JSON envelope stable; writes are tested through the recorded socket layer, and run live only by hand.
- `doctor --live` and `--live-form` read the real site: by hand or a scheduled health probe only. The legacy pages also need one site cookie from the user's own Chrome, read from its profile files (`INFOJOBS_CHROME_PROFILE`).
