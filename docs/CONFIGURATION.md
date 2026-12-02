# Configuration

## Environment variables (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `ROBOKO_LLM_PROVIDER` | `openai` | Default provider for projects |
| `ROBOKO_LLM_MODEL` | none | Model id, or `auto` |
| `ROBOKO_LLM_BASE_URL` | provider's | Required for `azure_foundry` and `openai_compatible` |
| `ROBOKO_DATA_DIR` | `./data` | Database and screenshots |
| `ROBOKO_DATABASE_URL` | SQLite in the data dir | Any SQLAlchemy URL |
| `ROBOKO_ALLOWED_HOSTS` | `localhost,127.0.0.1,::1` | Hostnames the web UI answers to |
| `ROBOKO_ENV_FILE` | `.env` | Where to read variables from |
| `CHROME_BIN`, `CHROMEDRIVER` | auto | Custom browser and driver paths |

## Model providers

| Provider | Key variable | Notes |
|---|---|---|
| `openai` | `OPENAI_API_KEY` | |
| `openrouter` | `OPENROUTER_API_KEY` | `auto` uses OpenRouter's own router |
| `anthropic` | `ANTHROPIC_API_KEY` | |
| `azure_foundry` | `AZURE_AI_API_KEY` | Set the base URL to your OpenAI-compatible endpoint |
| `ollama` | none | `http://localhost:11434/v1` |
| `lmstudio` | none | `http://localhost:1234/v1` |
| `openai_compatible` | `ROBOKO_LLM_API_KEY` | vLLM, LiteLLM and similar |

Only OpenRouter has been exercised against real applications so far. Reports from other providers are welcome.

### Models per step

Each project can use different models for `generate`, `agent`, `analyze` and `vision`:

```bash
roboko set-llm shop --provider anthropic --model auto --agent <model-id>
roboko models shop     # shows what each step will use
```

`vision` and screenshot-based review need a model that accepts images.

## Project settings (the test plan)

Edit under **Requirements & plan** or through `PUT /api/projects/{id}/plan`.

| Key | Default | Effect |
|---|---|---|
| `guide` | empty | Standing instructions the AI follows (guidance, not enforcement) |
| `allow_data_changes` | false | Permit tests that create, edit or delete |
| `test_prefix` | `ROBOKO TEST` | Records the cleanup may delete |
| `cleanup` | true | Delete test records after a data-changing case |
| `check_truncation` | true | Report cut-off text that hovering does not reveal |
| `approaches.vision_fallback` | true | Escalate to the screenshot agent when stuck |
| `approaches.second_opinion` | true | Re-check an AI "fail" before reporting a defect |
| `roles` | empty | Extra test accounts, chosen with test data `{"role": "admin"}` |
| `browsers`, `viewports` | chrome; desktop, tablet, mobile | Coverage and audits |
| `perf_targets` | load 3000 ms, TTFB 800 ms, 3000 KB | Performance audit limits |
| `exit_criteria` | see UI | The GO / NO-GO gate |

## Credentials

Stored per project in the database, **unencrypted**. The AI sees only placeholders such as `{{password}}`. API keys come from the environment and are never stored in the database.
