# Contributing

Thanks for helping! Setup is one command: `./setup.sh --no-start` (or `setup.ps1 -NoStart` on Windows). Then:

```bash
.venv/bin/pytest          # tests use a fake browser + scripted LLM: no Chrome or API key needed
.venv/bin/ruff check src tests
```

## Architecture (SOLID by design)

| Module | Single responsibility | Extension point |
|---|---|---|
| `llm/` | Talk to a model | `LLMClient` ABC; `register_provider()` / `register_kind()` |
| `ingest/parsers.py` | Document to text | `@register_parser(".ext")` |
| `generator.py` | Text to test cases | depends only on `LLMClient` |
| `browser/` | Drive a browser | `Page` ABC (Selenium is one implementation) |
| `executor.py` | Run one step on a `Page` | add an action in one place |
| `agent.py` / `replay.py` | AI exploration / script replay | both return an `Outcome` |
| `runner.py` | Orchestrate a run | `RunnerDeps` injects page and LLM factories |
| `reports.py` | Read-side analytics | pure functions over the DB |
| `services.py` | Use-cases shared by API and CLI | `api.py` and `cli.py` stay thin |

Rules of thumb: depend on the abstractions (`Page`, `LLMClient`), never on Selenium or a vendor inside core logic; add behaviour by registering, not by adding `if provider == ...` branches; keep modules small and single-purpose.

## Recipes

- **New LLM provider (OpenAI-style API):** `register_provider("name", {"kind": "openai", "base_url": ..., "api_key_env": ...})`, plus a README row.
- **New wire protocol:** subclass `LLMClient`, `register_kind("kind", YourClient)`.
- **New document format:** write `def parse(data: bytes) -> str` and decorate it with `@register_parser(".ext")`; add a test in `tests/test_units.py`.
- **New browser backend:** implement `browser.Page`, then pass a factory via `RunnerDeps(page_factory=...)`.
- **New step action:** add it to `executor.execute`, the agent prompt in `agent.py`, and a test using `FakePage`.

## Pull requests

Keep PRs focused, add tests, and fill in the PR template. For larger changes open an issue first.
