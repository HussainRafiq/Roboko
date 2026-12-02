# Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `No model configured` | Set `ROBOKO_LLM_MODEL` in `.env` (or the project's model) and restart |
| `LLM error: HTTP 401` | Wrong or missing API key variable for the provider |
| `Model ... returned an empty reply` | Choose another model for that step with `roboko set-llm` |
| Chrome does not start | Install or update Chrome; or set `CHROME_BIN` and `CHROMEDRIVER` |
| `./setup.sh: Permission denied` | `chmod +x setup.sh` |
| PowerShell blocks the script | Use `powershell -ExecutionPolicy Bypass -File setup.ps1` |
| `403 Host not allowed` | Add the hostname to `ROBOKO_ALLOWED_HOSTS` (only on networks you trust) |
| Errors about missing columns after an update | No migrations yet: back up and delete `data/roboko.db` |
| Blank page or splash screen in results | The app loads slowly; check the screenshots and try again |
| Cases are *skipped* | They would change data; see [Usage](USAGE.md#data-changing-tests) |
| Results are *inconclusive* | Open the run, look at the screenshot, and teach the right verdict |
| Runs are slow | First runs use the AI. Replays are faster; very heavy apps are still slow |

Still stuck? See [SUPPORT.md](../SUPPORT.md). Remove passwords, keys and private screenshots before sharing anything.
