"""Environment-driven settings. Single place that reads os.environ."""

from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> None:
    """Tiny .env loader so setup needs no extra dependency."""
    path = Path(os.environ.get("TESTPILOT_ENV_FILE", ".env"))
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def data_dir() -> Path:
    path = Path(os.environ.get("TESTPILOT_DATA_DIR", "./data")).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_url() -> str:
    return os.environ.get("TESTPILOT_DATABASE_URL") or f"sqlite:///{data_dir() / 'testpilot.db'}"


def default_llm_config() -> dict:
    """Global LLM defaults; a project's own config overrides these."""
    cfg = {
        "provider": os.environ.get("TESTPILOT_LLM_PROVIDER", "openai"),
        "model": os.environ.get("TESTPILOT_LLM_MODEL", ""),
        "base_url": os.environ.get("TESTPILOT_LLM_BASE_URL", ""),
    }
    return {k: v for k, v in cfg.items() if v}
