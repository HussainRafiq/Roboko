"""Remove what a data-changing test created, so runs do not pile up records.

Only records whose title starts with the project's test prefix may be deleted; the agent's click guard
enforces that, not just the prompt.
"""

from __future__ import annotations

from pathlib import Path

from .agent import explore
from .browser import Page
from .llm import LLMClient
from .recording import StepRecorder

MAX_STEPS = 24


def clean_up(page: Page, client: LLMClient, case: dict, *, base_url: str, credentials: dict, prefix: str,
             shot_dir: Path, rel: str) -> str:
    """Best effort. Returns a note for the result; never changes the test verdict."""
    task = {
        "title": f"Clean up after: {case['title']}",
        "description": f"Delete every record whose title starts with '{prefix}' that this test created. "
                       "Touch nothing else. If there is none, finish with pass.",
        "steps": [f"Find records titled '{prefix} ...'", "Delete each one and confirm"],
        "expected": f"No record titled '{prefix} ...' from this test remains",
        "guide": case.get("guide", ""), "knowledge": case.get("knowledge", []),
    }
    try:
        outcome = explore(page, client, task, base_url=base_url, credentials=credentials,
                          recorder=StepRecorder(shot_dir, rel), max_steps=MAX_STEPS,
                          guard="careful", test_prefix=prefix)
    except Exception as exc:
        return f"Cleanup failed ({type(exc).__name__}): check for leftover '{prefix}' records."
    if outcome.status == "passed":
        return "Cleanup reported done."
    return f"Cleanup not confirmed: check for leftover '{prefix}' records."
