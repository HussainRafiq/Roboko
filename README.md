# Roboko

**An open-source AI web tester.** Give it your requirements and a test account. It writes test cases, runs them in a real browser, records what worked, replays it without AI, and reports what it found.

[![CI](https://github.com/HussainRafiq/Roboko/actions/workflows/ci.yml/badge.svg)](https://github.com/HussainRafiq/Roboko/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

> **Status: early (v0.1).** It works, and it can be wrong. Check screenshots before trusting a verdict, and test only on a test workspace with a test account. See [Known limitations](#known-limitations).

## What it does

1. **Understands your project** from PDF, Excel, Word, CSV, Markdown or Gherkin files, plus a plain-language project guide.
2. **Designs tests**: positive, negative, boundary, security and usability cases, with data rows and requirement references.
3. **Chooses how to test** each case: browser agent, screenshot agent, API calls, keyword script or recorded replay.
4. **Records and replays**: a successful run is saved; later clean replays need no AI.
5. **Reviews its verdicts** with a second model call, and says *inconclusive* when unsure.
6. **Learns** per project from its own runs and your corrections.
7. **Audits and reports**: accessibility, performance, passive security and UI checks, defect lifecycle, GO / NO-GO sign-off.

Everything is managed from a web UI, a command line or a REST API.

## Quick start

You need **Python 3.10+** and **Google Chrome** (Docker needs neither).

```bash
git clone https://github.com/HussainRafiq/Roboko.git
cd Roboko
```

| Platform | One command |
|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File setup.ps1` |
| macOS / Linux | `./setup.sh` |
| Docker | `cp .env.example .env && docker compose up --build` |

Then add your model settings to `.env` and restart:

```ini
ROBOKO_LLM_PROVIDER=openrouter
ROBOKO_LLM_MODEL=auto
OPENROUTER_API_KEY=your-key
```

Open <http://127.0.0.1:8000>, press **+ New**, upload a requirements file (try [examples/login-requirements.md](examples/login-requirements.md)), then **Generate test cases** and **Run tests**.

Full instructions: **[docs/SETUP.md](docs/SETUP.md)**.

## How it works

```mermaid
flowchart LR
  Docs[Requirements + guide] --> Cases[(Test cases)]
  Cases --> Run
  Run -->|no recording| Agent[AI agent] --> Review[Independent review]
  Run -->|recording| Replay[Replay, no AI]
  Replay -->|UI changed| Agent
  Review --> Rec[(Recording)] --> Replay
  Review --> Lessons[(Lessons)] --> Agent
  Review & Replay --> Report[Defects, reports, sign-off]
```

## Documentation

| Document | Read it to |
|---|---|
| [Setup](docs/SETUP.md) | Install on Windows, macOS, Linux or Docker |
| [Usage](docs/USAGE.md) | Work with projects in the UI and CLI |
| [Configuration](docs/CONFIGURATION.md) | Choose models and settings |
| [Architecture](docs/ARCHITECTURE.md) | Understand and extend the code |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Fix common problems |
| [Roadmap](docs/ROADMAP.md) | Find something to work on |

## Safety first

Roboko clicks real buttons in real applications.

- Data-changing tests are **off** by default. In that mode the AI is refused clicks on controls that look like they change data or settings.
- Blind and unnamed clicks, calls, payments and log-out are refused for the AI agent.
- These click guards work from **English button names**, so they cannot catch everything.
- Page text and screenshots are sent to your model provider. Use a local model if that is not acceptable.
- Test passwords are stored **unencrypted** in a local database. The web UI has **no login**; keep it on localhost.
- Only test applications you are allowed to test. See [SECURITY.md](SECURITY.md).

## Known limitations

- Verdicts can be wrong, and runs on heavy apps can take minutes.
- Tried mainly against a small demo site and one Flutter application.
- Safety word lists and some checks assume English.
- No login, roles or database migrations yet.
- Only OpenRouter and Chrome have been exercised on real sites.
- Not yet covered: exploratory testing, load testing, visual regression, Safari, mobile apps.

## Community

Contributions are very welcome, including your first one.

- [Contributing](CONTRIBUTING.md): how we work
- [Code of Conduct](CODE_OF_CONDUCT.md): how we treat each other
- [Support](SUPPORT.md): where to ask for help
- [Security](SECURITY.md): reporting vulnerabilities
- [Governance](GOVERNANCE.md): who decides what
- [Changelog](CHANGELOG.md): what changed

Licensed under the [MIT License](LICENSE).
