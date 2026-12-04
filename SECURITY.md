# Security policy

## Reporting a vulnerability

Report it privately through the repository's GitHub security advisory form ("Report a vulnerability" under the Security tab). Do not open a public issue for it. Expect a first answer within a week.

Useful reports name the version (`CHANGELOG.md`), the command line and what happened. Leave out anything personal: no cookies, session tokens, passwords, CV text, account identifiers or raw page captures in issues, advisories or attachments. Redact them first; if a capture is needed, ask for a private channel.

## Scope
Keep Chrome’s DevTools port on the loopback interface. The browser session grants access to the signed-in account. Saved form snapshots and downloaded CVs can contain personal data.

This tool drives your own logged-in browser session. A bug that could send a write without its execute flag, leak a secret or session value into output or logs, or reach the network in the offline test suite is a security issue. Problems on the website itself go to the site's operator, not here.
