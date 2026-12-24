---
name: infojobs-cli
description: "InfoJobs via the infojobs CLI: search offers, screening questions, apply, applications, CV (oferta, candidatura)."
---

# InfoJobs CLI

1. Run `infojobs doctor` and `infojobs --help`. Every command, writes included, goes over plain HTTP and signs in by itself with `INFOJOBS_EMAIL` and `INFOJOBS_PASSWORD` (`INFOJOBS_PROFILE=NAME` selects `INFOJOBS_NAME_EMAIL`/`_PASSWORD`); run it with the secrets file loaded (`with-secrets infojobs ...`). `infojobs doctor --live` checks the session. If the CLI reports `bot_wall`, the legacy pages need the session cookies of the user's signed-in Chrome and it holds no newer ones (reads copy them from the profile files by themselves): open infojobs.net once in the user's Chrome and retry; never paste cookies.
2. Run `infojobs COMMAND --help` for the exact arguments. For less common reads, use `infojobs api --help`. The [endpoint catalogue](../docs/endpoints.md) describes the routes and examples.
3. Keep account output, saved forms and CV downloads private. For a live read, stop on a challenge or waiting-room response and follow the reported cool-down.

```sh
infojobs search 'guía de museo' --filter sinceDate=_7_DAYS
infojobs offer-data OFFER_CODE
infojobs questions OFFER_CODE --parsed
infojobs applications --parsed
infojobs status APPLICATION_ID --parsed
infojobs alerts --parsed
infojobs cv-list
```

Read screening questions before preparing an application. Use the actual field IDs and option values in the answers file. Fetch more search or application pages while `truncated` is true: `--cursor` takes `next_cursor`. A filter may exclude offers whose employer omitted that field.

Use `--form-file PATH` for a local preview or `--live-form` to read and save a form for later previews. Let the user review the exact preview and explicitly approve the write before using `apply --send` or `--commit` with `cv-update` or `profile-update`. Endpoint commands that list `--confirm` in their `--help` (cover letters, CV experiences, privacy forms, an alert's name) send once with `--confirm` after the same approval; the rest, and credentials, account closure and sign-out, only preview (`docs/COVERAGE.md`). If a result says a write may have happened, read back the current state before retrying.

Read the JSON envelope's `ok`, `outcome`, `exit_code`, and `error.next_step`. Use `infojobs selftest` for an offline check.

## Traps

- Pipes: `set -o pipefail` first, or the exit code you see is the pipe's, not the CLI's. Never `| head -c N` on JSON (it cuts the envelope mid-object): use `--json | jq '...'` or the limit flag (`--page N`; there is no `--limit`).
- Exit codes: 0 ok or preview, 1 local failure, 2 usage (fix the arguments), 3 not logged in or session expired, 4 upstream failed or response drift, 5 blocked or cool-down (stop and report, never loop), 6 a write was sent but not confirmed, a block or challenge on the write itself included (`write_happened: "unknown"`: it may have landed, read it back with the command in `next_step`, never resend). Read `ok`, `outcome`, `exit_code` and the `next_step` hint of the JSON envelope, not the message text.
- Filters are KEY=VALUE pairs, not flags: `infojobs search angular --filter sinceDate=_7_DAYS --page 1`. `infojobs offer-data OFFER_CODE` reads an offer as JSON, `infojobs offer OFFER_URL` as HTML.
- Writes: `--confirm` is accepted everywhere a write sends (`apply --confirm` = `--send`, `cv-update --confirm` = `--commit`): `infojobs apply OFFER_CODE --cv profile --dry-run` previews (`--cv profile|attachment` is required; with several CVs in the account, `--cv-code CODE` from `cv-list` picks one, else the form's preselected one goes), `--send` sends (only an approved text); `cv-update` and `profile-update` take `--dry-run` or `--commit`. `--parsed` turns `applications`, `status` and `alerts` into JSON.
- `apply --send` that ends in exit 6 with `message` `bot_wall`: the site refused the final POST with its browser check although reads pass, and the application may not have arrived. Do not resend: read `candidate.applied` in `offer-data`, then have the user apply on the offer's page.
