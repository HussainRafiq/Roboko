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

## Autopilot and the tester brain

`roboko autopilot <project>` (or the **Autopilot** button) writes a plan and cases if there are none, runs them, audits the app and records a GO / NO-GO decision.

Around each case Roboko also:
- decides what on screen would prove a pass, and whether the case changes data;
- asks an independent second review of the final screen; if the two disagree the result is **inconclusive** and needs a person;
- remembers routes that worked, and replaces current dates with placeholders;
- reports cut-off text only when hovering does not reveal it.

It is young software. Check screenshots before trusting a verdict, and expect extra model calls.

## Safety on real applications

| Setting | Default | Effect |
|---|---|---|
| Data changes (`roboko allow-data-changes`) | off | Cases that create, edit or delete are skipped; the AI cannot click data or settings controls |
| Always | on | No blind or unnamed clicks; no call, payment, hire or log-out buttons |
| `test_prefix` | `ROBOKO TEST` | With data changes on, only records showing this prefix may be deleted |
| `cleanup` | on | After a data-changing case, test records are deleted (best effort: check the result note) |
| Guide (`roboko guide <project> "..."`) | empty | Standing instructions for the AI, such as which workspace to use. Guidance, not enforcement |

These guards work from button names, so they cannot cover everything. **Use a test workspace and a test account.** Page text and screenshots are sent to your model provider; use a local model if that is not acceptable.

`roboko exclude-run <project> 3,4` leaves broken runs out of pass rate, trend and sign-off.

## The web UI: manage everything in one place

Open <http://127.0.0.1:8000> after setup. No build step, no extra services.

| Tab | What you manage |
|---|---|
| Overview | Pass rate, trend, open defects, coverage by type, traceability, release readiness, AI health summary |
| Requirements & plan | Upload or paste requirements; generate the test plan and test cases with AI; crawl the site; import Gherkin; edit scope, browsers, viewports, performance targets and exit criteria |
| Test cases | Search and filter; create and edit (steps, keyword script, data rows, API spec, approach); run selected; Gherkin view and export |
| Runs | Start runs (mode, browser, viewport, filters, URL override); live progress; per-case steps, screenshots and defect details; HTML report |
| Defects | Lifecycle (open, auto-retested, closed, reopened); reproduction steps, evidence, manual close or reopen |
| Audits | Accessibility, performance, security and UI audits; open findings by category; history |
| Sign-off | Exit criteria with evidence, GO / NO-GO, UAT approver, decision history |
| Settings | Project details, test credentials and roles, AI provider and model per project (with per-step overrides and what "auto" resolves to), delete project |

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

## Every testing approach, and the AI decides which one

Roboko supports the main ways of finding and driving elements as plug-in approaches, and picks one per test case.

| Approach | How Roboko does it |
|---|---|
| Accessibility-tree / role based | Elements are found by role and accessible name (button "Login", textbox "Email"), falling back to test id, id, attributes, text |
| Record and playback | The AI's first successful run is recorded; later runs replay it with no AI |
| Keyword-driven | Readable scripts (`Click button "Login"`) run deterministically; see `roboko/keywords.py` |
| Data-driven | `data_sets` rows run through the same flow; use `{{key}}` placeholders. Explore once, replay the other rows |
| Behaviour-driven (BDD) | `roboko import-feature` / `export-feature`; Scenario Outline + Examples become data rows; keyword-shaped scenarios need no AI |
| Model-based | `roboko discover` crawls the site into a page graph and generates path-coverage tests (state and transition coverage) |
| Self-healing | Broken locators are repaired locally by role and name similarity first (free); only then the AI re-learns the flow. Failed assertions are never healed: they are bugs |
| Natural-language / agentic | AI agent reads the page and decides each step |
| Vision | The agent also gets a screenshot; works for canvas or unlabelled widgets |
| API / network level | `approach: api` cases call the backend directly with status, JSON assertions and request chaining (`{{token}}`) |
| Coordinate based | Only as a last resort inside vision mode, flagged fragile in the recording |

**Who decides, and when**
1. *Design time:* the generator tags each case `ui` or `api` with a written reason, and uses data sets instead of near-duplicate cases. Imported BDD/keyword cases are `keyword` when every step is a known keyword. See `roboko strategy <project>`.
2. *Run time:* an escalation ladder, cheapest first: `replay (with local self-heal)` then `agent_dom` then `agent_vision`. It escalates only when the cheaper approach could not proceed (a test issue), never when the product itself failed.
3. *Your control:* set a case's `approach`, edit `plan.approaches.vision_fallback`, or use `--mode explore|replay`.

Visual regression (screenshot diffs) is on the roadmap.

## The web SQA process, automated

Roboko follows the standard web testing lifecycle. Web only for now; other test kinds are planned.

| SQA step | What Roboko does | Status |
|---|---|---|
| 1. Requirement analysis | Reads PDF/Excel/Word docs; scope, pages, roles, browsers, viewports and performance targets live in the project plan | Automated |
| 2. Test planning | `roboko plan --generate` writes a plan: scope, test types with automate-vs-manual decisions, entry and exit criteria | Automated |
| 3. Test case design | Boundary, negative, validation, security and usability cases with preconditions, test data and requirement refs; test accounts per role | Automated |
| 4. Execution: functional | AI explores and records, then replays with no AI | Automated |
| 4. Execution: UI and responsive | Console errors, broken links and images, missing title/viewport meta, horizontal overflow at desktop, tablet and mobile sizes | Automated |
| 4. Execution: cross-browser | `--browser chrome\|firefox\|edge`, `--viewport 390x844` (Safari not yet) | Automated |
| 4. Execution: accessibility | axe-core WCAG rules. Keyboard and screen-reader review stay manual | Partly automated |
| 4. Execution: performance | Load time, TTFB, page weight and slow requests against your targets. Load and stress testing not yet | Partly automated |
| 4. Execution: security | Passive checks only: HTTPS, security headers, cookie flags, mixed content. No active SQLi/XSS probing | Partly automated |
| 4. Execution: API and database | Not yet | Planned |
| 4. Execution: exploratory | Not yet; stays a human skill for now | Planned |
| 5. Defect management | Real bugs vs broken tests are told apart. Defects get severity, repro steps, expected vs actual and a screenshot, then open -> auto-retest on every run -> closed -> reopened if it returns | Automated |
| 6. Regression | Recorded suites replay on every run; failed assertions are never "healed" away | Automated |
| 7. UAT | Business approver is recorded at sign-off (`--uat-approve "Name"`); the testing itself is human | Human step tracked |
| 8. Reporting and sign-off | Pass rate, executed %, high-priority cases, open defects, browser coverage and audits are checked against the exit criteria for a GO / NO-GO decision (`roboko signoff`, exit code 1 on NO-GO) | Automated |
| 9. Post-release | `roboko run shop --test-type smoke --base-url https://prod.example.com`; failures become tracked defects | Automated |

```bash
roboko plan shop --generate                 # steps 1-2
roboko generate shop                        # step 3
roboko run shop --test-type smoke           # entry smoke
roboko run shop --browser firefox           # cross-browser
roboko audit shop --pages /login,/cart      # a11y, perf, security, UI, responsive
roboko defects shop                         # lifecycle state of every bug
roboko signoff shop --uat-approve "Dana"    # go / no-go with evidence
```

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
