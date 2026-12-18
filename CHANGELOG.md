# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Added
- Test generation from PDF, Excel, Word, CSV, Markdown and Gherkin documents.
- Testing approaches: browser agent, screenshot agent, replay with self-heal, keyword, data-driven, API, model-based.
- Test planning, audits, defect lifecycle, GO / NO-GO sign-off and analytics.
- Web UI, CLI and REST API; multiple projects; several model providers with per-step models.
- Independent verdict review, project guide, per-project learning and verdict corrections.
- Safety: click guards, data changes off by default, test-record cleanup.
- Support for Flutter web applications.

### Fixed
- Recorded checks keep the current week (`30 Nov – 6 Dec 2026`, also with a hyphen or em dash) and common English dates as placeholders, so a replay the next week does not look like a product defect.

### Security
- Only run screenshots are served; the data folder and database are not.
- Host and origin checks on the local server; Docker publishes to localhost only.

### Note
The database schema changed several times before the first release. Delete `data/roboko.db` from earlier checkouts.
