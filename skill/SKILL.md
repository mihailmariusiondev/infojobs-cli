---
name: infojobs-cli
description: Use the InfoJobs candidate CLI to search offers, read application or CV data, and preview form changes.
---

# InfoJobs CLI

1. Run `infojobs doctor` and `infojobs --help`. Every command, writes included, goes over plain HTTP and signs in by itself with `INFOJOBS_EMAIL` and `INFOJOBS_PASSWORD` (`INFOJOBS_PROFILE=NAME` selects `INFOJOBS_NAME_EMAIL`/`_PASSWORD`); run it with the secrets file loaded (`with-secrets infojobs ...`). `infojobs doctor --live` checks the session. If the CLI reports `bot_wall`, InfoJobs wants a fresh `reese84` token and the owner Chrome holds no newer one (reads copy it from the profile files by themselves): open infojobs.net once in the owner Chrome and retry; never paste cookies.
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

Read screening questions before preparing an application. Use the actual field IDs and option values in the answers file. Fetch more application pages while `next_page` is set. A filter may exclude offers whose employer omitted that field.

Use `--form-file PATH` for a local preview or `--live-form` to read and save a form for later previews. Let the user review the exact preview and explicitly approve the write before using `apply --send` or `--commit` with `cv-update` or `profile-update`. All other write commands only preview. If a result says a write may have happened, read back the current state before retrying.

Read the JSON envelope's `ok`, `outcome`, `exit_code`, and `error.next_step`. Use `infojobs selftest` for an offline check.
