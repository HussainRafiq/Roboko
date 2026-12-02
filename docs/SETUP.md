# Setup

## Requirements

| Need | Version | Notes |
|---|---|---|
| Python | 3.10 or newer | `python --version` |
| Google Chrome | current | Selenium downloads the matching driver itself. Firefox and Edge are optional |
| A model | any supported provider | A cloud API key, or a local server such as Ollama or LM Studio |
| Git | any | To clone the repository |

## Windows

```powershell
git clone https://github.com/HussainRafiq/Roboko.git
cd Roboko
powershell -ExecutionPolicy Bypass -File setup.ps1
```

The script creates `.venv`, installs Roboko, creates `.env` and starts the web UI. Add `-NoStart` to skip starting.

Later:

```powershell
.\.venv\Scripts\roboko.exe serve
```

## macOS and Linux

```bash
git clone https://github.com/HussainRafiq/Roboko.git
cd Roboko
./setup.sh            # add --no-start to only install
```

Later: `.venv/bin/roboko serve` (or `make run`).

On Debian or Ubuntu you may first need `sudo apt install python3-venv`.

## Docker

Chromium is included in the image.

```bash
cp .env.example .env   # then add your key
docker compose up --build
```

The UI is published on `127.0.0.1:8000` only. Data is kept in the `roboko-data` volume.

To use a model server running on your host from inside Docker, set `ROBOKO_LLM_BASE_URL=http://host.docker.internal:11434/v1`.

## Manual install

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
roboko serve
```

## Connect a model

Edit `.env` and restart. Examples:

```ini
# OpenRouter
ROBOKO_LLM_PROVIDER=openrouter
ROBOKO_LLM_MODEL=auto
OPENROUTER_API_KEY=your-key
```

```ini
# Local Ollama (nothing leaves your machine)
ROBOKO_LLM_PROVIDER=ollama
ROBOKO_LLM_MODEL=<a model you have pulled, with vision for screenshot mode>
```

All providers and options: [CONFIGURATION.md](CONFIGURATION.md).

## Check that it works

```bash
roboko --help
pytest                  # no API key needed; the browser test is skipped without Chrome
```

## Upgrade

```bash
git pull
pip install -e ".[dev]"
```

There are no database migrations yet. If a release changes the schema (see [CHANGELOG](../CHANGELOG.md)), back up and delete `data/roboko.db`.

## Uninstall

Delete the project folder. Everything, including the database and screenshots, lives inside it unless you changed `ROBOKO_DATA_DIR`.
