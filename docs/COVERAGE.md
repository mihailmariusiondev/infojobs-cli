# Coverage: every InfoJobs candidate feature and its command

Every page and action a signed-in candidate has on infojobs.net is a command, read or write (`infojobs --help`, `infojobs api --help`). Writes preview by default; `--confirm` (`--send` for `apply`, `--commit` for the CV and profile forms, `--confirm` also works there) sends the request once, never retried. The catalogue behind the table is `endpoints.json`; `docs/endpoints.md` links each route to its recorded fixture.

Employer messages: the candidate site has no message inbox. Recruiters write by e-mail and WhatsApp, and what they do on an application shows as events in `status ID --parsed` (timeline) and `application-summary`; there is nothing else to read or reply to.

<!-- table:start -->
| Site feature | Command | Status |
|---|---|---|
| `GET www.infojobs.net/webapp/offers/search` | `search` | done |
| `GET www.infojobs.net/{municipality}/{slug}/of-i{offerCode}` | `offer` | done |
| `GET www.infojobs.net/webapp/3/offer-searcher/offer/{offerCode}` | `offer-data` | done |
| `GET www.infojobs.net/candidate/applications/list.xhtml` | `applications` | done |
| `GET www.infojobs.net/candidate/applications/list-events.xhtml` | `status` | done |
| `GET www.infojobs.net/webapp/candidate/offerapplication/1/home-timeline-summary` | `application-summary` | done |
| `GET www.infojobs.net/candidate/application/index.xhtml` | `questions` | done |
| `POST www.infojobs.net/candidate/application/apply.xhtml` | `apply` | done: `--send`/`--commit`, proven on a test account 14/12/2026 |
| `GET candidate-web.gw.infojobs.net/3/personal-cv` | `cv-attachment` | done |
| `GET candidate-web.gw.infojobs.net/3/personal-cv/file` | `download-cv` | done |
| `GET www.infojobs.net/webapp/curriculum` | `cv-list` | done |
| `GET www.infojobs.net/webapp/1/candidate/cv-management/cv/{cvCode}` | `cv` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-text-form` | done |
| `POST www.infojobs.net/candidate/cv/cv-edit/text-cv-run.xhtml` | `cv-update` | done: `--send`/`--commit`, proven on a test account 14/12/2026 |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `personal-data-form` | done |
| `POST www.infojobs.net/candidate/cv/cv-edit/personal-data-run.xhtml` | `profile-update` | done: `--send`/`--commit`, proven on a test account 14/12/2026 |
| `POST www.infojobs.net/candidate/create-profile/get-province-from-postal-code.xhtml` | `province-by-postcode` | done |
| `GET candidate-web.gw.infojobs.net/1/city` | `cities-by-postcode` | done |
| `GET web.gw.infojobs.net/5/cv/suggestion` | `cv-suggestions` | done |
| `GET web.gw.infojobs.net/2/cover-letter` | `cover-letters` | done |
| `GET web.gw.infojobs.net/3/personal-cv` | `cv-attachment-card` | done |
| `GET web.gw.infojobs.net/2/candidate/cv-management/completeness/{candidateId}` | `cv-completeness` | done |
| `GET web.gw.infojobs.net/2/candidate/decision-tools/skillstest` | `skill-tests` | done |
| `GET www.infojobs.net/webapp/2/candidate/offer-search/job-preferences` | `job-preferences` | done |
| `GET candidate-web.gw.infojobs.net/3/cv/suggestion` | `application-cv-suggestions` | done |
| `GET candidate-web.gw.infojobs.net/1/competencies` | `application-competencies` | done |
| `GET www.infojobs.net/candidate/my-infojobs.xhtml` | `candidate-home` | done |
| `GET www.infojobs.net/candidate/cv/view/index.xhtml` | `view-cv` | done |
| `GET www.infojobs.net/ofertas-empleo` | `offer-directory` | done |
| `GET www.infojobs.net/ofertas-trabajo` | `search-page` | done |
| `GET www.infojobs.net/webapp/candidate/offer-search/1/recent-searches-summary` | `recent-searches-summary` | done |
| `GET www.infojobs.net/webapp/candidate/offer-search/1/search-by-job-preferences` | `search-by-job-preferences` | done |
| `GET www.infojobs.net/webapp/candidate/offers/2/home-recommendations` | `recommended` | done |
| `GET www.infojobs.net/webapp/consent/interaction` | `consent-interaction` | done |
| `GET www.infojobs.net/webapp/offers/search/last-searches` | `recent-searches` | done |
| `GET www.infojobs.net/webapp/companies/search` | `companies` | done |
| `GET www.infojobs.net/webapp/offer-alerts/validate-by-filters` | `validate-offer-alert` | done |
| `GET web.gw.infojobs.net/2/dictionary/study` | `dictionary-study` | done |
| `GET web.gw.infojobs.net/2/dictionary/industry` | `dictionary-industry` | done |
| `GET web.gw.infojobs.net/2/dictionary/professional-level` | `dictionary-professional-level` | done |
| `GET web.gw.infojobs.net/2/dictionary/staff` | `dictionary-staff` | done |
| `GET web.gw.infojobs.net/2/dictionary/reporting-to` | `dictionary-reporting-to` | done |
| `GET web.gw.infojobs.net/2/dictionary/category` | `dictionary-category` | done |
| `GET web.gw.infojobs.net/2/dictionary/salary-period` | `dictionary-salary-period` | done |
| `GET www.infojobs.net/ofertas-empleo/{category}` | `offer-directory-category` | done |
| `GET www.infojobs.net/ofertas-trabajo/{category}` | `search-category-page` | done |
| `GET www.infojobs.net/candidate/account/index.xhtml` | `account-settings` | done |
| `GET www.infojobs.net/candidate/cv-views/index.xhtml` | `cv-viewers` | done |
| `GET www.infojobs.net/candidate/job-preferences/edit` | `edit-job-preferences` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/certifications` | `certifications` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/cover-letter` | `edit-cover-letter` | done |
| `GET www.infojobs.net/candidate/saved-searches/list.xhtml` | `alerts` | done |
| `GET www.infojobs.net/candidate/settings/settings-privacy/advertising-users.xhtml` | `advertising-users` | done |
| `GET www.infojobs.net/candidate/settings/settings-privacy/block-companies.xhtml` | `block-companies` | done |
| `GET www.infojobs.net/candidate/settings/settings-privacy/settings-personalized-ads.xhtml` | `settings-personalized-ads` | done |
| `GET www.infojobs.net/candidate/settings/settings-privacy/watching-companies.xhtml` | `watching-companies` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-edit-employment-status` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-edit-experience` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-edit-job-preferences` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-edit-languages-data` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-edit-other-data` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-edit-skills` | done |
| `GET www.infojobs.net/candidate/cv/cv-edit/edit.xhtml` | `cv-edit-studies-data` | done |
| `GET www.infojobs.net/candidate/cv-views/companies.xhtml` | `companies-viewing-cv` | done |
| `POST www.infojobs.net/candidate/settings/settings-privacy/update-advertising.xhtml` | `update-advertising` | done: `--confirm`, not run on a test account |
| `POST www.infojobs.net/candidate/settings/settings-privacy/update-personalized-ads.xhtml` | `update-personalized-ads` | done: `--confirm`, not run on a test account |
| `POST www.infojobs.net/candidate/settings/settings-privacy/update-companies.xhtml` | `update-companies-visibility` | done: `--confirm`, not run on a test account |
| `POST www.infojobs.net/candidate/settings/settings-privacy/search-block-companies.xhtml` | `search-block-companies` | done |
| `POST www.infojobs.net/jobsearch/search-results/list.xhtml` | `legacy-search-offers` | done |
| `GET www.infojobs.net/candidate/applications/hide-inscripcion.xhtml` | `hide-application` | not sent: a GET whose `dgv` token comes from the applications page; preview only |
| `GET www.infojobs.net/webapp/offers/search/{searchId}` | `search-by-id` | done |
| `GET www.infojobs.net/webapp/offers/alerts/{alertId}/search` | `alert-offers` | done |
| `GET www.infojobs.net/candidate/settings/settings-cancel-account/cancel-account.xhtml` | `cancel-account-options` | done |
| `POST www.infojobs.net/candidate/settings/settings-cancel-account/update-opciones-baja.xhtml` | `update-account-closure-options` | not sent: account closure options |
| `GET www.infojobs.net/candidate/saved-searches/delete-alert.xhtml` | `delete-alert` | not sent: a GET whose `dgv` token comes from the alerts page; preview only |
| `POST www.infojobs.net/candidate/savedSearches/edit_saved_searches_name.xhtml` | `rename-alert` | done: `--confirm`, not run on a test account |
| `POST www.infojobs.net/jobsearch/last-offer-search/delete-last-offer-search.xhtml` | `delete-last-search` | done: `--confirm`, not run on a test account |
| `GET www.infojobs.net/candidate/account/takeout.xhtml` | `export-account-data` | not sent: asks InfoJobs for a copy of the account data; preview only |
| `GET www.infojobs.net/logout.xhtml` | `sign-out` | not sent: ends the session the CLI itself uses |
| `GET www.infojobs.net/settings/communications` | `communications-settings` | done |
| `GET accounts.infojobs.net/security/accounts/login-modify/email-responsive.xhtml` | `change-email-form` | done |
| `GET accounts.infojobs.net/security/accounts/login-modify/password-responsive.xhtml` | `change-password-form` | done |
| `GET www.infojobs.net/candidate/dashboard.xhtml` | `candidate-dashboard` | done |
| `GET www.infojobs.net/candidate/help/index.xhtml` | `candidate-help` | done |
| `GET www.infojobs.net/jobsearch/search-results/list.xhtml` | `legacy-search-page` | done |
| `GET web.gw.infojobs.net/2/cover-letter/{coverLetterId}` | `cover-letter` | done |
| `GET www.infojobs.net/candidate/offer-search/by-job-preferences` | `offers-by-preferences-page` | done |
| `POST accounts.infojobs.net/security/accounts/login-modify/modify-email-responsive-run.xhtml` | `change-email` | not sent: changes the login e-mail (credentials) |
| `POST accounts.infojobs.net/security/accounts/login-modify/modify-password-responsive-run.xhtml` | `change-password` | not sent: changes the password (credentials) |
| `POST web.gw.infojobs.net/2/cover-letter` | `add-cover-letter` | done: `--confirm`, not proven live yet (gateway CSRF renewal read from the web bundle) |
| `PUT web.gw.infojobs.net/2/cover-letter/{coverLetterId}` | `update-cover-letter` | done: `--confirm`, not proven live yet (gateway CSRF renewal read from the web bundle) |
| `DELETE web.gw.infojobs.net/2/cover-letter/{coverLetterId}` | `delete-cover-letter` | done: `--confirm`, not proven live yet (gateway CSRF renewal read from the web bundle) |
| `POST www.infojobs.net/jobsearch/search-results/create-alert.xhtml` | `create-alert` | not sent: no recorded request confirms the method and body |
| `GET web.gw.infojobs.net/1/offer-search/candidate/searches/summary-new-offers` | `new-offers` | done |
| `POST web.gw.infojobs.net/2/offer-search/ai-search/filters` | `ai-search-filters` | not sent: a model call; preview only |
| `GET www.infojobs.net/webapp/curriculum/{curriculumId}` | `cv-experiences` | done |
| `GET www.infojobs.net/webapp/curriculum/{curriculumId}/experiences/{experienceId}` | `cv-experience` | done |
| `POST www.infojobs.net/webapp/curriculum/{curriculumId}/experiences` | `add-cv-experience` | done: `--confirm`, proven on a test account 15/12/2026 |
| `PUT www.infojobs.net/webapp/curriculum/{curriculumId}/experiences/{experienceId}` | `update-cv-experience` | done: `--confirm`, proven on a test account 15/12/2026 |
| `DELETE www.infojobs.net/webapp/curriculum/{curriculumId}/experiences/{experienceId}` | `delete-cv-experience` | done: `--confirm`, proven on a test account 15/12/2026 |
| `PUT www.infojobs.net/webapp/curriculum/{curriculumId}/experiences/complete` | `complete-cv-experiences` | done: `--confirm`, not run on a test account |
| `GET web.gw.infojobs.net/1/cv/suggestion/experience/{suggestionId}` | `cv-experience-suggestion` | done |
| `PUT web.gw.infojobs.net/2/cv/suggestion/experience/{cvId}/status` | `answer-cv-experience-suggestion` | not sent: a suggestion answer; preview only |
<!-- table:end -->
