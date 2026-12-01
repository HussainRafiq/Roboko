"""Replay a recorded script with no LLM involved."""

from __future__ import annotations

from .agent import Outcome
from .browser import AssertionFailed, Page, StepError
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
        except AssertionFailed as exc:  # the app no longer shows what it should: a real bug
            recorder.log(page, desc, "failed", str(exc))
            return Outcome("failed", f"Assertion failed at '{desc}': {exc}", recorder.logs,
                           failure_type="product_defect")
        except StepError as exc:  # element missing: UI changed or locator went stale
            recorder.log(page, desc, "failed", str(exc))
            return Outcome("failed", f"Replay failed at '{desc}': {exc}", recorder.logs,
                           failure_type="test_issue")
        recorder.log(page, desc, "passed")
    return Outcome("passed", "Replay passed", recorder.logs, recording)
