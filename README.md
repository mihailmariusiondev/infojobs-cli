# InfoJobs CLI

An unofficial command-line client for the InfoJobs candidate site. Search offers, read application status and CVs, and prepare form changes locally. Version 1.1.0, [MIT licensed](LICENSE).

## Install

From the checkout, with Python 3.11.5 or later:

```sh
git clone https://github.com/mihailmariusiondev/infojobs-cli.git && cd infojobs-cli
python3 -m pip install .
```

Run `infojobs doctor` and `infojobs selftest` for local checks. Both work without Chrome or an InfoJobs account.

## Connect without a browser (HTTP transport)

Import the site's cookies once; reads then go over plain HTTP with that cookie file, and Chrome is not needed again until the session needs a real sign-in.

```sh
infojobs auth login --cookie-file cookies.json    # or --cookie-file - for stdin, or --from-chrome (one CDP read)
infojobs doctor --live
```

The file is a JSON list of cookies (`name`, `value`, `domain`, `path`, `secure`, `expires`). It is stored 0600 under `${XDG_DATA_HOME:-~/.local/share}/infojobs-cli/cookies.json`; rotated cookies the site sets are written back. `infojobs auth status` shows the cookie names, `auth logout` deletes the file. Writes (`apply --send`, CV and profile `--commit`) still use the Chrome transport below. `INFOJOBS_TRANSPORT=chrome|http|auto` forces one (default `auto`: HTTP once the cookie file exists). A lapsed session is renewed over HTTP through the OAuth redirects; if that fails the command reports `login_required`, and importing fresh cookies fixes it.

## Connect Chrome

Start Chrome with a dedicated profile and a local DevTools port. Open InfoJobs in that browser and sign in.

```sh
google-chrome --user-data-dir="$HOME/.config/infojobs-chrome" --remote-debugging-port=9222
infojobs doctor --live
infojobs cv-list
```

`doctor --live` reads Chrome's tab list and checks the session through the CLI's own tab, so no InfoJobs tab has to be open. A signed-out session reports `login_required`. Copy [config.example](config.example) to `${XDG_CONFIG_HOME:-~/.config}/infojobs-cli/config` to change the defaults. Matching environment variables take precedence.

| Setting | Default | Purpose |
|---|---|---|
| `INFOJOBS_CDP_PORT` | `9222` | Local DevTools port |
| `INFOJOBS_CDP_LOCK` | unset | Optional lock shared with other local Chrome clients |
| `INFOJOBS_TRANSPORT` | `auto` | `chrome`, `http` or `auto` (HTTP once a cookie file exists) |
| `INFOJOBS_USER_AGENT` | recent Chrome on Linux | User-Agent of the HTTP transport; use the one of the browser the cookies came from |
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

`OFFER_CODE` comes from search results or the `of-i…` token in an offer link. `applications --parsed` gives each application's ID, title, company and statuses. Use `--page` while `next_page` is set. `status --parsed` gives the event timeline, CV, cover letter and screening answers.

`apply`, `cv-update` and `profile-update` preview offline by default. Supply `--form-file PATH` or use the last saved form. `--live-form` reads and saves a fresh local snapshot. Changes require `apply --send` or `cv-update` / `profile-update --commit`. Other write commands only preview, including hiding applications and changing alerts or cover letters. Screening answers are a JSON object keyed by field IDs from `questions --parsed`. The form encoding is ISO-8859-15. The preview shows the encoded text.

```sh
infojobs apply OFFER_CODE --cv profile --answers-file answers.json --form-file application.json
infojobs cv-update --text-file cv.txt --form-file cv-form.json
```

Keep saved forms under `${XDG_STATE_HOME:-~/.local/state}/infojobs-cli/forms/`, raw outputs and PDFs private. They can contain candidate information. Chrome supplies the session. A lapsed session may use the site's authorization endpoint to renew it. Sign in through Chrome if the command reports `login_required`. If InfoJobs is rate limiting, use the cool-down shown by the command.

## Command help

Run `infojobs COMMAND --help` for paths, parameters and modes. The [endpoint catalogue](docs/endpoints.md) links native routes and example responses.

<!-- cli-help:start -->

<details>
<summary>infojobs --help</summary>

```text
usage: infojobs [-h] [--json] [--soft-drift] COMMAND ...

Read InfoJobs using an existing signed-in Chrome session (DevTools port INFOJOBS_CDP_PORT, default 9222).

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
  apply [--search-id SEARCH_ID] [--page PAGE] [--sort-by SORT_BY] [--form-file FORM_FILE | --live-form] [--dry-run | --send] [--answers-file ANSWERS_FILE] [--cover-letter-file COVER_LETTER_FILE] --cv {profile,attachment} OFFER_CODE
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
  alert-offers [--query KEY=VALUE] ALERT_ID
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
  cv --code CODE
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
  add-cover-letter --fields-file FIELDS_FILE
      Preview saving a new cover letter; --fields-file is JSON {"name": ..., "text": ...}; never sent.
  update-cover-letter --fields-file FIELDS_FILE COVER_LETTER_ID
      Preview changing a saved cover letter; --fields-file is JSON {"name": ..., "text": ...}; never sent.
  delete-cover-letter COVER_LETTER_ID
      Preview deleting a saved cover letter; never sent.

Companies and account:
  companies COMPANY_NAME
      Look up an employer by company name. Example: infojobs companies ACME.
  account-settings [--query KEY=VALUE]
      Account settings page (HTML).

Setup:
  doctor [--live]
      Offline diagnostic: versions, state, auth source, exit codes. Use doctor --live to check Chrome and the signed-in session; it needs no open InfoJobs tab.
  auth [--cookie-file FILE] [--from-chrome] {login,status,logout}
      Import, check or drop the cookie file the HTTP transport uses (no Chrome needed afterwards).
  drift [--live]
      Check endpoints.json: fixtures offline; --live re-fetches the evidence bundles (public static JS).
  selftest [--live]
      Exercise each task read and show its result. Offline uses recorded responses.
Writes default to previews. Apply, CV and profile previews use --form-file or the last saved form.
Use --live-form to read the current form through Chrome and save it locally. --dry-run is optional.
Only apply --send and CV/profile --commit execute; all other writes are preview-only.
Output is one JSON envelope (exit 0 ok, 2 usage, 3 session, 4 upstream, 5 blocked).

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
| 3 | `session` | Chrome or InfoJobs session unavailable |
| 4 | `upstream`, `drift`, `write_unverified` | Site response changed, request failed, or write confirmation was missing |
| 5 | `blocked` | Rate limit, challenge or waiting room |

On error, `error.write_happened` is `true` for a confirmed write, `false` when no write landed, or `null` when the result is unknown. Check the account before retrying an unknown write.

## Offline checks

Run `uv run --locked pytest` for the network-blocked suite. `infojobs selftest` checks the task reads against fixtures. `infojobs drift` checks fixture paths and `drift --live` compares pinned public assets. Regenerate the README help with `uv run --locked --python 3.12 python scripts/command-inventory.py --write`.

See the [changelog](CHANGELOG.md) and [security policy](SECURITY.md).
