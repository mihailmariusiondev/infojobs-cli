# InfoJobs CLI

An unofficial command-line client for the InfoJobs candidate site. Search offers, read application status and CVs, and prepare form changes locally. Version 1.1.0, [MIT licensed](LICENSE).

## Install

From the checkout, with Python 3.11.5 or later:

```sh
git clone https://github.com/mihailmariusiondev/infojobs-cli.git && cd infojobs-cli
python3 -m pip install .
```

Run `infojobs doctor` and `infojobs selftest` for local checks. Both work without an InfoJobs account.

## Sign in (plain HTTP, no browser)

The CLI signs in by itself with the account's email and password, read from the environment (never from argv, never printed):

```sh
export INFOJOBS_EMAIL=you@example.com INFOJOBS_PASSWORD=...     # or INFOJOBS_<PROFILE>_EMAIL / _PASSWORD with INFOJOBS_PROFILE=<PROFILE>
infojobs auth login        # optional: every command signs in by itself when it has no session
infojobs doctor --live
```

It posts what the site's own login page posts (`/webapp/1/iam-candidate/login`), keeps the cookies in a 0600 file under `${XDG_DATA_HOME:-~/.local/share}/infojobs-cli/` (`cookies.json`, or `cookies-<profile>.json`) and writes rotated cookies back. A lapsed session is renewed through the OAuth redirects, then by a new sign-in. A wrong password, or a request for the code InfoJobs sends by mail, stops the CLI for an hour. `infojobs auth status` shows cookie names, `auth logout` deletes the file. Every command, writes included (`apply --send`, the consent, CV and profile `--commit`), goes over HTTP. Two-step (emailed code) sign-in is not implemented: the account must not ask for one.

Legacy pages (`.xhtml`) use the session cookies of the user's own signed-in Chrome (`INFOJOBS_CHROME_PROFILE`, read from disk; no browser is started); when they lapse, open infojobs.net in Chrome and retry. `infojobs auth wall` copies them on demand, saved as `wall.json` and shared by every profile; the sign-in and the JSON endpoints do not need them.

`auth login --cookie-file FILE` (or `-` for stdin) instead imports a JSON list of cookies (`name`, `value`, `domain`, `path`, `secure`, `expires`). Copy [config.example](config.example) to `${XDG_CONFIG_HOME:-~/.config}/infojobs-cli/config` to change the defaults. Matching environment variables take precedence.

| Setting | Default | Purpose |
|---|---|---|
| `INFOJOBS_EMAIL`, `INFOJOBS_PASSWORD` | unset | Account to sign in with (environment only) |
| `INFOJOBS_PROFILE` | unset | Selects `INFOJOBS_<PROFILE>_EMAIL` / `_PASSWORD` and its own cookie file |
| `INFOJOBS_USER_AGENT` | the user's own Chrome, from its profile | Overrides the User-Agent header of the HTTP transport |
| `INFOJOBS_CHROME_PROFILE` | `~/.config/google-chrome` | Chrome user-data dir whose Cookies file holds the session cookies (read from disk, never launched) |
| `INFOJOBS_READ_INTERVAL` | `0` | Minimum seconds between requests. Live selftest uses at least 10 |

## Examples

```sh
infojobs search 'guía de museo' --filter sinceDate=_7_DAYS
infojobs offer-data OFFER_CODE
infojobs questions OFFER_CODE --parsed
infojobs applications --parsed
infojobs status APPLICATION_ID --parsed
infojobs alerts --parsed
infojobs cv-list
```

`OFFER_CODE` comes from search results or the `of-i…` token in an offer link. `applications --parsed` gives each application's ID, title, company and statuses. `search`, `applications --parsed` and `alerts --parsed` always carry `truncated` and `next_cursor` (null when nothing is left); pass it to `--cursor` (the same as `--page`) for the next page. A command whose `data` is a list (`cv-list`, `cover-letters`) has both beside `data`. `status --parsed` gives the event timeline, CV, cover letter and screening answers.

`apply`, `cv-update` and `profile-update` preview offline by default. Supply `--form-file PATH` or use the last saved form. `--live-form` reads and saves a fresh local snapshot. Changes require `apply --send` or `cv-update` / `profile-update --commit`. Other write commands only preview, including hiding applications and changing alerts or cover letters. Screening answers are a JSON object keyed by field IDs from `questions --parsed`. The form encoding is ISO-8859-15. The preview shows the encoded text.

```sh
infojobs apply OFFER_CODE --cv profile --answers-file answers.json --form-file application.json
infojobs cv-update --text-file cv.txt --form-file cv-form.json
```

Keep saved forms under `${XDG_STATE_HOME:-~/.local/state}/infojobs-cli/forms/`, raw outputs and PDFs private. They can contain candidate information. A lapsed session is renewed by itself; `login_required` means the email and password are not set. If InfoJobs is rate limiting, use the cool-down shown by the command (one file per `INFOJOBS_PROFILE`). A browser-check stop ends when the user's Chrome has newer session cookies: open infojobs.net there, wait half a minute, retry once.

## Command help

Run `infojobs COMMAND --help` for paths, parameters and modes. The [endpoint catalogue](docs/endpoints.md) links native routes and example responses.

<!-- cli-help:start -->

<details>
<summary>infojobs --help</summary>

```text
usage: infojobs [-h] [--json] [--soft-drift] COMMAND ...

InfoJobs candidate CLI over plain HTTP: signs itself in with INFOJOBS_EMAIL and INFOJOBS_PASSWORD (no browser).

positional arguments:
  COMMAND       A task command below, or an endpoint command (infojobs api --help)

options:
  -h, --help    show this help message and exit
  --json        Accepted before or after the command; output is always JSON
  --soft-drift  Compatibility flag. Optional fields warn by default.

Find offers:
  search [--page PAGE] [--filter KEY=VALUE] [keyword]
      Search offers (JSON). Common filters: sinceDate=_24_HOURS|_7_DAYS|_15_DAYS, sortBy=PUBLICATION_DATE|RELEVANCE, provinceIds=ID, teleworkingIds=IDS (ids from aggregation.* of an unfiltered search). Quote multi-word search terms.
  offer OFFER_URL
      Read an offer page by its URL (HTML) with the account's application state.
  offer-data [--query KEY=VALUE] OFFER_CODE
      Offer details as JSON by offer code or of-i token: description, salary, requirements, applied state.
  recommended
      Offers InfoJobs recommends to this account (candidate home).
  search-by-job-preferences [--query KEY=VALUE]
      Offers that match the account's saved job preferences.

Apply:
  questions [--search-id SEARCH_ID] [--page PAGE] [--sort-by SORT_BY] [--parsed] OFFER_CODE
      Read the offer's screening questions (--parsed: JSON with field ids and options).
  apply [--search-id SEARCH_ID] [--page PAGE] [--sort-by SORT_BY] [--form-file FORM_FILE | --live-form] [--dry-run | --send] [--answers-file ANSWERS_FILE] [--cover-letter-file COVER_LETTER_FILE] --cv {profile,attachment} [--cv-code CODE] OFFER_CODE
      Preview an application (default) or, with --send, send one the user approved. --answers-file: JSON {field id: option id or text}.

Track applications:
  applications [--hidden] [--page PAGE] [--parsed]
      List applications and their statuses (raw HTML; --parsed returns JSON items with ids, next_page).
  status [--hidden] [--parsed] APPLICATION_ID
      Read one application's timeline (raw HTML; --parsed returns JSON: events, CV, cover letter, sent answers).
  application-summary
      Summary of recent application events (new statuses since last visit).
  application-hide [--query KEY=VALUE] APPLICATION_ID
      Preview hiding one application from the list; never sent.

Saved searches and alerts:
  alerts [--parsed]
      List the saved alerts (raw HTML; --parsed returns JSON items with id, name, created, search_url).
  alert-create
      Preview creating an alert from the account's current search; never sent. InfoJobs builds the alert from the last legacy search in the session (`infojobs api legacy-search-offers --query keyword=...`); no recorded HTTP request confirms the method and body.
  alert-offers [--query KEY=VALUE] [--cursor CURSOR] ALERT_ID
      Offers of one saved alert.
  alert-rename ALERT_ID NAME
      Preview renaming a saved alert; never sent.
  alert-delete [--query KEY=VALUE] ALERT_ID
      Preview deleting a saved alert; never sent (example: infojobs alert-delete 12345).
  recent-searches
      The account's last offer searches.
  new-offers
      How many new offers each saved search has.

CV and profile:
  cv-list
      List the account's CVs.
  cv [--code CODE]
      Read a CV including personal data, experience, skills, education, and text.
  cv-update [--code CODE] --text-file TEXT_FILE [--form-file FORM_FILE | --live-form] [--dry-run | --commit]
      Preview or explicitly update the free-text CV.
  profile-update [--code CODE] --fields-file FIELDS_FILE [--form-file FORM_FILE | --live-form] [--dry-run | --commit]
      Preview or explicitly update name, contact, or URLs.
  download-cv --out OUT
      Save the stored CV attachment PDF to a new file (--out).
  cv-attachment
      Metadata of the stored CV attachment (file name, size, date).
  cv-viewers [--query KEY=VALUE]
      Which companies viewed the CV (HTML page).

Cover letters:
  cover-letters
      List the saved cover letters.
  cover-letter COVER_LETTER_ID
      Read one saved cover letter by id.
  add-cover-letter --fields-file FIELDS_FILE [--confirm]
      Preview saving a new cover letter; --fields-file is JSON {"name": ..., "text": ...}; --confirm sends it.
  update-cover-letter --fields-file FIELDS_FILE [--confirm] COVER_LETTER_ID
      Preview changing a saved cover letter; --fields-file is JSON {"name": ..., "text": ...}; --confirm sends it.
  delete-cover-letter [--confirm] COVER_LETTER_ID
      Preview deleting a saved cover letter; --confirm deletes it.

Companies and account:
  companies COMPANY_NAME
      Look up an employer by company name. Example: infojobs companies ACME.
  account-settings [--query KEY=VALUE]
      Account settings page (HTML).

Setup:
  doctor [--live]
      Offline diagnostic: versions, state, auth source, exit codes. Use doctor --live to check the signed-in session.
  auth [--cookie-file FILE] {login,status,logout,wall}
      Sign in with the stored email and password (login), check or drop the cookie file the HTTP transport uses. wall keeps only the legacy-page session cookie of a cookie file, or of the user's Chrome profile without --cookie-file (reads do that by themselves; shared by every profile). login --cookie-file imports cookies instead of signing in.
  drift [--live]
      Check endpoints.json: fixtures offline; --live re-fetches the evidence bundles (public static JS).
  selftest [--live]
      Exercise each task read and show its result. Offline uses recorded responses.
Writes default to previews. Apply, CV and profile previews use --form-file or the last saved form.
Use --live-form to read the current form and save it locally. --dry-run is optional.
Only apply --send, CV/profile --commit and the endpoint commands that take --confirm execute (docs/COVERAGE.md); the rest are preview-only.
Output is one JSON envelope (exit 0 ok, 2 usage, 3 session, 4 upstream, 5 blocked, 6 sent but unconfirmed).

Advanced: `infojobs api --help` lists the 75 endpoint commands; call them as `infojobs api COMMAND` or `infojobs COMMAND`.
```

</details>

<details>
<summary>infojobs api --help</summary>

```text
usage: infojobs api COMMAND [ARGS] (same as infojobs COMMAND)

Endpoint commands, one per recorded InfoJobs route; each has --help:
  add-cv-experience                Preview adding a CV experience
  advertising-users                Open promotional communication settings
  ai-search-filters                Preview turning a natural-language prompt into search filters (AI search)
  answer-cv-experience-suggestion  Preview accepting or rejecting a suggested CV experience (status accepted|rejected)
  application-competencies         application competencies
  application-cv-suggestions       application cv suggestions
  block-companies                  Open the blocked companies settings
  cancel-account-options           Open the account cancellation options
  candidate-dashboard              Open candidate dashboard from the legacy menu
  candidate-help                   Open candidate help from the menu
  candidate-home                   Open candidate home
  certifications                   Open the certifications editor
  change-email                     Preview changing the account email
  change-email-form                Open the email address change form
  change-password                  Preview changing the account password
  change-password-form             Open the password change form
  cities-by-postcode               profile postcode city lookup
  communications-settings          Open communication preferences
  companies-viewing-cv             Open who views the CV through the candidate menu
  complete-cv-experiences          Preview marking the CV experience section complete (PUT without body)
  consent-interaction              Read consent interaction status
  create-alert                     Preview creating an alert from the current legacy search (wire method unresolved: sendFormByAjax is outside the inspected assets)
  cv-attachment-card               CV attachment card
  cv-completeness                  CV completeness
  cv-edit-employment-status        Open the CV employment status editor
  cv-edit-experience               Open the CV experience editor
  cv-edit-job-preferences          Open the CV job preferences editor
  cv-edit-languages-data           Open the CV languages data editor
  cv-edit-other-data               Open the CV other data editor
  cv-edit-skills                   Open the CV skills editor
  cv-edit-studies-data             Open the CV studies data editor
  cv-experience                    Read one CV experience
  cv-experience-suggestion         Read a suggested CV experience
  cv-experiences                   List a CV's experiences
  cv-suggestions                   CV suggestions
  cv-text-form                     CV text form
  delete-alert                     Preview deleting a saved alert
  delete-cv-experience             Preview deleting a CV experience
  delete-last-search               Preview deleting a recent search
  dictionary-category              Read the category dictionary
  dictionary-industry              Read the industry dictionary
  dictionary-professional-level    Read the professional-level dictionary
  dictionary-reporting-to          Read the reporting-to dictionary
  dictionary-salary-period         Read the salary-period dictionary
  dictionary-staff                 Read the staff dictionary
  dictionary-study                 Read the study dictionary
  edit-cover-letter                Open the cover letter editor
  edit-job-preferences             Open the job preferences editor
  export-account-data              Preview requesting account data
  hide-application                 Preview hiding an application
  job-preferences                  candidate job preferences
  legacy-search-offers             Search offers from the legacy form
  legacy-search-page               Read the legacy offer results URL
  offer-directory                  Open the offer directory
  offer-directory-category         Open the offer directory for a category
  offers-by-preferences-page       Read more offers matching the candidate preferences
  personal-data-form               personal profile form
  province-by-postcode             profile postcode province lookup
  recent-searches-summary          Read the recent-search summary
  rename-alert                     Preview renaming a saved alert
  search-block-companies           Search companies from the blocked-company form
  search-by-id                     Open results for an existing search
  search-category-page             Open the offer results for a category
  search-page                      Open the offer results page
  settings-personalized-ads        Open the personalized advertising settings
  sign-out                         Preview signing out
  skill-tests                      CV skills tests
  update-account-closure-options   Preview saving account cancellation options
  update-advertising               Preview saving promotional communication settings
  update-companies-visibility      Preview saving employer-visible CV settings
  update-cv-experience             Preview updating a CV experience
  update-personalized-ads          Preview saving personalized advertising settings
  validate-offer-alert             Check alert availability for offer filters
  view-cv                          Open the CV overview
  watching-companies               Open the employer-visible CV settings
```

</details>

<!-- cli-help:end -->

## JSON and exit status

Each command prints a JSON envelope with `schema_version`, `ok`, `outcome`, `exit_code`, `data` and `error`. `--json` is accepted on either side of the command. Raw HTML is returned as a string under `data`. Parsed reads validate required fields. Optional schema differences appear under `warnings`.

| Exit | Outcome | Meaning |
|---|---|---|
| 0 | `ok`, `preview` | Command or preview succeeded |
| 1 | `failed` | Local failure or public bundle drift |
| 2 | `usage` | Invalid arguments or unsupported operation |
| 3 | `session` | InfoJobs session unavailable (sign-in failed or credentials missing) |
| 4 | `upstream`, `drift` | Site response changed or request failed |
| 5 | `blocked` | Rate limit, challenge or waiting room on a read, a sign-in refused or waiting for a code sent by mail, or a cool-down that was already running (nothing was sent) |
| 6 | `unconfirmed` | A write was sent and got no plain yes or no: a cut connection, a 5xx, a block or challenge on the write itself, or a read-back that does not show it. It may have landed |

On error, `error.write_happened` is `true` for a confirmed write, `false` when no write landed, or `"unknown"` with exit 6 (`error.code` is then `upstream` and `error.message` names the cause). `next_step` gives the read that settles it; never resend an unknown write without it.

## Offline checks

Run `uv run --locked pytest` for the network-blocked suite. `infojobs selftest` checks the task reads against fixtures. `infojobs drift` checks fixture paths and `drift --live` compares pinned public assets. Regenerate the README help with `uv run --locked --python 3.12 python scripts/command-inventory.py --write`.

See the [changelog](CHANGELOG.md) and [security policy](SECURITY.md).
