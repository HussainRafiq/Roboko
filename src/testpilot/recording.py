"""Step logs and screenshot capture, kept apart from the logic that produces steps."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .browser import Page


@dataclass
class StepLog:
    n: int
    description: str
    status: str  # passed | failed
    error: str = ""
    screenshot: str = ""  # path relative to the data dir

    def to_dict(self) -> dict:
        return asdict(self)


class StepRecorder:
    """Collects StepLogs and saves a screenshot per step into `shot_dir`."""

    def __init__(self, shot_dir: Path, rel_prefix: str):
        self.shot_dir, self.rel_prefix = shot_dir, rel_prefix.strip("/")
        self.logs: list[StepLog] = []
        self._start = time.time()

    @property
    def elapsed(self) -> float:
        return time.time() - self._start

    def log(self, page: Page, description: str, status: str, error: str = "") -> None:
        n = len(self.logs) + 1
        name = f"step_{n}.png"
        shot = ""
        try:
            self.shot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(str(self.shot_dir / name))
            shot = f"{self.rel_prefix}/{name}"
        except Exception:  # screenshots are best-effort
            pass
        self.logs.append(StepLog(n, description, status, error, shot))
