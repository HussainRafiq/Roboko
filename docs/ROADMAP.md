# Roadmap

Pick anything here. Open an issue first for large items so we can agree on the design.

## Good first issues
- [ ] A parser for another document format
- [ ] Try a model provider other than OpenRouter and report or fix what breaks
- [ ] Try setup on macOS or Linux and improve the docs
- [ ] More audit checks (`@register_check`)
- [ ] Example projects in `examples/`
- [ ] Export recordings as standalone Selenium or pytest code

## Reliability (most wanted)
- [ ] A suite of different sample applications (plain HTML, React, Flutter, non-English) run in CI
- [ ] Make blocked button names configurable per project and not English-only
- [ ] Faster replay on heavy single-page apps
- [ ] Better date handling in recorded checks (week ranges, other formats and languages)

## Safe for teams
- [ ] Login, roles and permissions for the web UI
- [ ] Encrypt stored credentials; secret manager support
- [ ] Database migrations (Alembic)
- [ ] Job queue and parallel runs

## More testing
- [ ] Exploratory testing agent
- [ ] Visual regression (screenshot comparison)
- [ ] Playwright backend and Safari/WebKit
- [ ] Network interception and mocking
- [ ] Load testing
- [ ] Authorised active security scanning (OWASP ZAP)

## Integrations
- [ ] Scheduled runs with alerts
- [ ] Jira and GitHub Issues export
- [ ] Slack and Teams notifications
- [ ] Record a human session by hand

## Later
- [ ] Mobile applications and full API suites
