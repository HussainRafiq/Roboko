# Architecture

```mermaid
flowchart LR
  UI[Web UI] & CLI --> S[services] --> DB[(Database)]
  Docs --> Ingest --> Gen[generator] --> DB
  UI & CLI --> R[runner]
  R --> Brain[brain: design and review]
  R --> L[learning]
  R --> A[approaches: replay, keyword, agent, vision, api]
  A --> P[Page interface] --> Selenium
  A & Brain & L & Gen --> LLM[LLMClient] --> Providers
  R --> D[defects] --> DB
  DB --> Reports[reports and sign-off]
```

## Modules (`src/roboko/`)

| Module | Responsibility |
|---|---|
| `api.py`, `cli.py`, `web/` | Entry points; no business logic |
| `services.py` | Use cases shared by API and CLI |
| `runner.py` | Runs cases through the approach ladder |
| `approaches.py`, `strategy.py` | Testing approaches and when to use each |
| `agent.py`, `replay.py`, `executor.py` | AI exploration, deterministic replay, one step on a page |
| `recordings.py`, `recording.py` | Stored scripts per data row; step logs and screenshots |
| `brain.py`, `learning.py` | Checks, independent review, dates, lessons |
| `cleanup.py`, `truncation.py` | Remove test records; cut-off text |
| `browser/` | `Page` interface and the Selenium implementation |
| `llm/` | `LLMClient`, providers, per-step model routing |
| `ingest/`, `generator.py`, `bdd.py`, `keywords.py`, `model.py` | Where test cases come from |
| `audits/` | Accessibility, performance, security and UI checks |
| `defects.py`, `reports.py`, `signoff.py`, `plan.py` | Defect lifecycle, analytics, release gate |
| `security.py` | Host and origin protection for the local server |

## Design rules

- Core logic depends on `Page` and `LLMClient`, never on Selenium or a vendor.
- Extend by registering, not by adding `if provider == ...` branches.
- A verdict must be evidence-based. Prefer *inconclusive* to a guess.
- Safety limits that matter are enforced in code, not only in prompts.
- Tests run without a browser or API key, using `FakePage` and `ScriptedLLM`.

## Extension points

| To add | Do this |
|---|---|
| A provider with an OpenAI-style API | `register_provider(name, preset)` |
| A new wire protocol | Subclass `LLMClient`; `register_kind` |
| A document format | `@register_parser(".ext")` |
| A testing approach | `@register_approach` on an `Approach` subclass |
| An audit | `@register_check` on a `Check` subclass |
| A browser backend | Implement `Page` (and `BrowserInspector` for audits) |

## The approach ladder

`replay` (with local self-heal) → `agent_dom` → `agent_vision`. It escalates only when a cheaper approach **could not proceed**. A product failure ends it. A case that changes data gets one attempt.
