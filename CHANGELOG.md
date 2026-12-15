# Changelog

## Unreleased

- A bot-wall stop (`bot_wall`, one hour) now ends by itself as soon as the owner Chrome profile holds a `reese84` token the saved one lacks, so opening infojobs.net in Chrome after a stop lets the very next command through; the same token again still stops with no repeat. A command that meets a running bot-wall stop answers `bot_wall` with its next step, not a generic `retry_after`.
- The pacing and cool-down file is per `INFOJOBS_PROFILE` (`rate`, `rate-test_a`): a test account's wrong password or refused session no longer stops the real account for an hour.

- A mistyped command or flag is a usage envelope (exit 2) that names the bad word and puts the corrected full command in `next_step` (`Did you mean \`infojobs doctor --live\`?`), else the `--help` to run. `cli-session` pin bumped for its `hint()`.

- `--confirm` on the endpoint commands that change something: cover letters (add, update, delete), CV experiences (add, update, delete, complete), the three privacy forms, `rename-alert` and `delete-last-search`. One request, never repeated; gateway writes take the CSRF token from `/api/session/validate` first (the 412 they answer without it was seen live). `--confirm` also aliases `apply --send` and `cv-update`/`profile-update --commit`. Credentials, account closure and sign-out stay preview-only. New `docs/COVERAGE.md`. Proven on a test account: CV experience add, update and delete; the cover-letter and privacy writes are untried live (the bot wall stopped the session).

- `search-by-job-preferences` and `job-preferences` on an account without saved job preferences end in `no_job_preferences` (exit 4, not retryable) instead of `http_error` 404 and a drift report; the site answers `job-preferences-not-found`.
- Session code (Chrome-profile cookies and User-Agent, curl_cffi fingerprint, the one-time renewal on a refused token, pacing, cool-down, atomic cookie file) now comes from the shared `cli-session` library. The `rate` state file is JSON (until, reason, last); an older bare timestamp still reads as a cool-down. A stop without `Retry-After` now cools down for an hour instead of a minute; consecutive requests wait at least `INFOJOBS_READ_INTERVAL` (one to three seconds by default) after the previous response.
- The bot-wall token is read by itself from the owner Chrome profile's files (missing, lapsed or refused; one repeat), requests use that Chrome's User-Agent and a curl_cffi Chrome TLS fingerprint; `auth wall` without a file does the copy on demand.
- Browser-free sign-in: `infojobs auth login` (and any command without a session) posts the email and password from `INFOJOBS_EMAIL` / `INFOJOBS_PASSWORD` (`INFOJOBS_PROFILE` for other accounts). Writes (`apply --send`, consent, CV and profile `--commit`) now go over HTTP; The Chrome transport (CDP tabs, `INFOJOBS_TRANSPORT`, `INFOJOBS_CDP_*`, the websocket dependency) was deleted. New `auth wall` imports the `reese84` bot-wall token; a wall page ends in `bot_wall`. `auth login --from-chrome` was removed.
- HTTP transport: `infojobs auth login|status|logout` keeps the site's cookies in a 0600 file and reads (every command but `apply --send` and the CV/profile `--commit`) go over plain HTTP with no Chrome. Chrome stays the transport until a cookie file exists, and for writes.
- `doctor --live` checks the session through the CLI's own tab instead of requiring an open InfoJobs tab (`infojobs_tab_missing` is gone); a signed-out session is `login_required`. The `infojobs_tab` and `login_page` fields of its `live` object are replaced by `session`.
- Replace candidate and account fixtures with fictional examples, including the PDF.
- Require Python 3.11.5 or later for the patched Soup Sieve dependency.

- Open and close a dedicated Chrome tab for reads. Keep refreshed gateway tokens in memory and renew them ahead of expiry.
- Add fixture and live task selftests. Drift rows identify the failing command and field.
- Check discovered offers until selftest finds screening questions. Mark the check as not applicable when none are present and report unexpected application form changes as drift.
- Warn by default about missing, null, empty or differently typed optional fields. Build the offer detail schema from multiple recorded offers.
- Report login redirects and rate limits separately so a read retry follows the appropriate next step.
- Resume a lapsed InfoJobs session instead of failing with `login_required`: a read bounced to the OAuth authorize URL, or answered 401 by the site, loads the authorize URL once in the CLI's own tab and retries once.

- **Breaking preview change.** `apply`, `cv-update` and `profile-update` preview offline by default, with or without `--dry-run`. They use `--form-file` or a saved local form. Use `--live-form` to read and save a current form through Chrome.

- **Breaking change.** Removed `segmentation`, an advertising and analytics payload, and six duplicate advanced command names. Use `recommended` for `home-recommendations`, `alerts` for `saved-searches`, `alert-offers` for `search-offers-for-alert`, `recent-searches` for `last-searches`, `new-offers` for `searches-new-offers`, and `companies NAME` for `search-companies --query q=NAME`.

- `alert-create`: the api-only `create-alert` as a task command (preview only, like the other alert writes).
- `alerts --parsed`: `{items, count}` with each alert's id, name, creation date and search link instead of the raw HTML page.

## 1.1.0 (2026-11-29)

- Task layer: `infojobs --help` lists only 34 task commands grouped by job-hunt task; new task names `recommended`, `application-hide`, `alerts`, `alert-offers`, `alert-rename`, `alert-delete`, `recent-searches`, `new-offers` and `companies` over existing routes. Write task commands are previews only.
- `infojobs api --help` lists the endpoint layer; every endpoint command keeps its name and output and still works as `infojobs COMMAND`.
- `offer-data` accepts the `of-i…` token of an offer URL.
- MIT licence, security policy.

## 1.0.0 (2026-11-28)

- First packaged release: named commands for the recorded candidate web endpoints, envelope v2 and the family exit table, previews before every write, `doctor`, `drift`, offline test suite.
