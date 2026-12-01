"""Replay a recorded script with no LLM involved."""

from __future__ import annotations

from .agent import Outcome
from .browser import Page, StepError
from .executor import describe, execute
from .recording import StepRecorder


def replay(
    page: Page,
    recording: dict,
    *,
    base_url: str,
    credentials: dict,
    recorder: StepRecorder,
) -> Outcome:
    for step in recording["steps"]:
        desc = describe(step)
        try:
            execute(page, step, base_url=base_url, credentials=credentials)
        except StepError as exc:
            recorder.log(page, desc, "failed", str(exc))
            return Outcome("failed", f"Replay failed at '{desc}': {exc}", recorder.logs)
        recorder.log(page, desc, "passed")
    return Outcome("passed", "Replay passed", recorder.logs, recording)
