# Roboko

**Open-source AI web testing. Describe your use cases once; Roboko writes the tests, runs them in Chrome, records them, and replays them with no AI the next time.**

1. **Ingest** use cases from PDF, Excel, Word, CSV, Markdown, or plain text.
2. **Generate** test cases with an LLM of your choice.
3. **Explore**: on the first run an AI agent drives Chrome (Selenium) to execute each case, and every successful step is *recorded*.
4. **Replay**: later runs execute the recording directly. It is fast, free and deterministic. If the UI changed and a replay breaks, the AI re-explores and re-records ("self-heal").
5. **Report**: pass rate, trends, flaky tests, top failures, per-run HTML reports with screenshots, and an optional AI health summary.

Multiple projects, each with its own URL, test credentials, documents, test cases and LLM settings.

## One-click setup

| Platform | Command |
|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File setup.ps1` |
| macOS / Linux | `./setup.sh` |
| Docker (includes Chromium) | `docker compose up --build` |

Each creates the environment, installs everything, copies `.env.example` to `.env`, and starts the dashboard at <http://127.0.0.1:8000>. Requires Python 3.10+ and Chrome (Docker needs neither).

Then put your LLM key in `.env` and set the model, for example:

```
ROBOKO_LLM_PROVIDER=openrouter
ROBOKO_LLM_MODEL=<any model id your provider offers>
OPENROUTER_API_KEY=...
```

## Quick tour (CLI)

```bash
roboko project-create shop --url https://shop.example.com --username qa@example.com --password '...'
roboko add-doc shop ./use-cases.xlsx
roboko generate shop
roboko run shop            # 1st run: AI explores + records. Later runs: replay.
roboko analytics shop
```

Everything is also available in the dashboard and the REST API (`/docs` for OpenAPI).

## LLM providers

Per-project or global; keys are read from environment variables, not stored in the DB.

| `provider` | Notes |
|---|---|
| `openai`, `openrouter`, `anthropic` | Set the matching `*_API_KEY` |
| `ollama`, `lmstudio` | Local models; no key needed |
| `azure_foundry` | Set `base_url` to your OpenAI-compatible endpoint and `AZURE_AI_API_KEY` |
| `openai_compatible` | Any other OpenAI-style server (vLLM, LiteLLM, ...): set `base_url` |

Use a model that follows JSON instructions reliably; the agent needs one JSON action per step.

## Works like a QA / SQA engineer (web only, for now)

- **Test design, not just happy paths:** generated cases use equivalence partitioning, boundary values, negative and error-guessing tests, basic security (e.g. protected pages need login) and usability checks. Each has a type (`smoke`, `functional`, `negative`, `boundary`, `validation`, `security`, `usability`, `regression`), priority, preconditions, test data and a **requirement reference** for traceability.
- **Real bugs vs broken tests:** every failure is classified. A failed assertion is a *product defect*; a missing element or an LLM/automation problem is a *test issue*. Only test issues trigger self-heal, so Roboko never "heals" a real bug away.
- **Auto bug reports:** each product defect gets a report with severity, steps to reproduce, expected vs actual, environment and a screenshot.
- **Traceability and coverage:** analytics show requirement-to-test status, coverage by type, defects by severity, and flaky tests.
- **Suites and CI gates:** `roboko run shop --test-type smoke --priority high`. The command exits with code 1 if any test fails.

Scope: web applications in Chrome. Mobile, API and performance testing are on the [roadmap](docs/ROADMAP.md).

## Security notes

- Test credentials are sent to the browser only. The LLM sees placeholders like `{{password}}`, never values.
- Credentials are stored in plain text in the local SQLite DB. Use dedicated test accounts and run Roboko only on machines you trust.
- Only test applications you are authorised to test.

## How it works

```mermaid
flowchart LR
  Docs[PDF / XLSX / DOCX] --> Ingest --> Gen[Generator + LLM] --> Cases[(Test cases)]
  Cases --> Runner
  Runner -->|no recording| Agent[AI agent explore] -->|record| Rec[(Recording)]
  Runner -->|has recording| Replay
  Rec --> Replay -->|breaks| Agent
  Agent & Replay --> Page[Page: Selenium]
  Runner --> Results[(Results)] --> Reports[Analytics + HTML]
```

## Contributing

Designed to be extended without touching core code (see [CONTRIBUTING.md](CONTRIBUTING.md)): new LLM provider, new document format, or a new browser backend (e.g. Playwright) is a single small file each. Good first issues are listed in [docs/ROADMAP.md](docs/ROADMAP.md).

MIT licensed.
