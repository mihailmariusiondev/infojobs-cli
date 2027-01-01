# Changelog

## Unreleased

- `cli-session` 0.2.0: every request is added to the count the site tools share, and waits there when the user's caps file sets a figure for InfoJobs. `soupsieve` is pinned.
- A login page that redirects to the waiting room is `queue_fair`, exit 5, and starts the cool-down: the password was still posted.
- `apply --cv attachment` on an account with no stored CV file is `no_cv_attachment`, not `drift`. That answer is no longer retryable and `next_step` says how to go on.
- `selftest --live` marks an account without a stored CV file or job preferences as `n.a.`, not as a failure.
- `auth login` and `auth wall`: a `--cookie-file` that is missing or is not JSON is a usage error (exit 2), not an unexpected local error.
- `download-cv` refuses an existing `--out` file, or a missing folder, before the download (exit 2 `invalid_output_file`).
- A sign-in that InfoJobs answers with a request for a verification code sent by mail is `mfa_required`, exit 5, and starts a one-hour stop: until it ends no command posts the password again, each one repeats `mfa_required`, and `next_step` says how to go on (it was `login_failed`, exit 4, `retryable: true`, and the next command posted the password again).
- A login page answered with a 403, 405 or 429 starts the cool-down and the password is not posted. The same answer while a lapsed session is being resumed is a stop too, no longer a reason to sign in again.
- A 403 or 429 whose page was cut half-way starts the cool-down like a whole one: it was a retryable network error, and the next request went out at once.
- Errors say what to do: a 404 or 410 is no longer retryable, a closed or already applied offer no longer asks to fix the arguments, and a missing login says when the credentials are not set in the process.
- The CV experience commands name their argument `CV_CODE` and refuse the numeric `id` of `cv-list`, which InfoJobs answers with a 404. `cv` without `--code` reads the only CV.
- The help of the cover letter commands says that `--confirm` sends. `doctor` gives `next_command`.
- A write that InfoJobs refuses with a 403, 429, challenge or browser check is no longer reported as not sent: it may have landed. It ends in exit 6, `outcome` `unconfirmed`, `error.code` `upstream`, `write_happened` `"unknown"`, never retryable, and `next_step` names the read that settles it. A timeout, a 5xx or a read-back that does not show the change, which were exit 4 `write_unverified` with `write_happened` null or true, now end the same way. Ctrl+C, SIGTERM or an unexpected error during a write too, instead of a traceback and no envelope. A cool-down that was already running is still exit 5 and a missing session exit 3: nothing was sent.
- `search`, `applications --parsed` and `alerts --parsed` always carry `truncated` and `next_cursor`, and `--cursor` is accepted for `--page`. So do the offer lists `search-by-id`, `alert-offers` (both take `--cursor`) and `search-by-job-preferences`. A command whose `data` is a list has both keys beside `data`.
- `cli-session` pin moved: a mistyped word gets a suggestion only when a valid one is one slip away, and an expired session cookie in the Chrome profile no longer counts as a newer one.

- Every command that takes an offer code accepts the whole `of-i…` token of an offer URL, as the help says. It was sent as typed, and an open offer came back as `offer_closed` or `drift`. A cut token is `invalid_id` (exit 2) before any request, in the JSON envelope for every command (`questions`, `apply` and `--cv-code` printed a traceback), and `offer` refuses a URL whose token is not 30 hex characters.

- `apply --cv-code CODE` picks which portal CV goes with the application when the account has several (`cv-list` shows the codes); a code the form does not offer stops before sending. Without the flag, the CV the form preselects is sent: its list was dropped from the request before. The preview shows the choice in `cv.code`.

- A `bot_wall` stop (InfoJobs asks for a browser check) lasts one hour, or ends sooner once the user's own Chrome holds a newer session, for example after they open infojobs.net there. A command that meets a running stop answers `bot_wall` with its next step, not a generic `retry_after`.

- A mistyped command or flag is a usage envelope (exit 2) that names the bad word and puts the corrected full command in `next_step` (`Did you mean \`infojobs doctor --live\`?`), else the `--help` to run. `cli-session` pin bumped for its `hint()`.

- `--confirm` on the endpoint commands that change something: cover letters (add, update, delete), CV experiences (add, update, delete, complete), the three privacy forms, `rename-alert` and `delete-last-search`. One request, never repeated; gateway writes take the CSRF token from `/api/session/validate` first. `--confirm` also aliases `apply --send` and `cv-update`/`profile-update --commit`. Credentials, account closure and sign-out stay preview-only. New `docs/COVERAGE.md`.

- `search-by-job-preferences` and `job-preferences` on an account without saved job preferences end in `no_job_preferences` (exit 4, not retryable) instead of `http_error` 404 and a drift report; the site answers `job-preferences-not-found`.
- Session code (Chrome-profile cookies, the one-time renewal on a refused session, pacing, cool-down, atomic cookie file) now comes from the shared `cli-session` library. The `rate` state file is JSON (until, reason, last); an older bare timestamp still reads as a cool-down. A stop without `Retry-After` now cools down for an hour instead of a minute; consecutive requests wait at least `INFOJOBS_READ_INTERVAL` (one to three seconds by default) after the previous response.
- The legacy-page session cookies are read by themselves from the user's Chrome profile files (missing, lapsed or refused; one repeat); `auth wall` without a file does the copy on demand.
- Browser-free sign-in: `infojobs auth login` (and any command without a session) posts the email and password from `INFOJOBS_EMAIL` / `INFOJOBS_PASSWORD`. Writes (`apply --send`, consent, CV and profile `--commit`) now go over HTTP; the Chrome transport (CDP tabs, `INFOJOBS_TRANSPORT`, `INFOJOBS_CDP_*`, the websocket dependency) was deleted. New `auth wall` imports the legacy-page session cookie. `auth login --from-chrome` was removed.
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
