"""Replay a recorded script with no LLM involved.

If a locator breaks, replay first tries to self-heal locally (no AI): it looks for the element
with the same role and a near-identical accessible name, runs the step on it, and stores the
refreshed locators in the recording.
"""

from __future__ import annotations

import copy
from difflib import SequenceMatcher

from .agent import Outcome
from .browser import AssertionFailed, Page, StepError
from .browser.locators import accessible_name, build_locators, implicit_role
from .executor import describe, execute
from .recording import StepRecorder
from .recordings import compact

HEAL_THRESHOLD = 0.8
HEALABLE = ("click", "type", "select")


def _similar_element(page: Page, hint: dict) -> dict | None:
    wanted = (hint.get("name") or "").lower()
    if not wanted:
        return None
    best, best_score = None, 0.0
    for el in page.snapshot()["elements"]:
        if implicit_role(el) != hint.get("role") and el.get("tag") != hint.get("tag"):
            continue
        score = SequenceMatcher(None, wanted, accessible_name(el).lower()).ratio()
        if score > best_score:
            best, best_score = el, score
    return best if best_score >= HEAL_THRESHOLD else None


def replay(
    page: Page,
    recording: dict,
    *,
    base_url: str,
    credentials: dict,
    recorder: StepRecorder,
    data: dict | None = None,
    heal_locators: bool = True,
) -> Outcome:
    steps = compact(copy.deepcopy(recording["steps"]))
    values = {**credentials, **(data or {})}
    healed = 0
    for step in steps:
        desc = describe(step)
        try:
            execute(page, step, base_url=base_url, credentials=values)
        except AssertionFailed as exc:  # the app no longer shows what it should: a real bug
            recorder.log(page, desc, "failed", str(exc))
            return Outcome("failed", f"Assertion failed at '{desc}': {exc}", recorder.logs,
                           failure_type="product_defect")
        except StepError as err:  # element missing: UI changed or locator went stale
            error = err
            element = (_similar_element(page, step["hint"])
                       if heal_locators and step["action"] in HEALABLE and step.get("hint") else None)
            if element is not None:
                try:
                    execute(page, step, base_url=base_url, credentials=values, idx=element["i"])
                    step["locators"] = build_locators(element)
                    step["hint"] = {"role": implicit_role(element), "name": accessible_name(element),
                                    "tag": element.get("tag", "")}
                    healed += 1
                    recorder.log(page, f"{desc} (self-healed locator)", "passed")
                    continue
                except StepError as retry:
                    error = retry
            recorder.log(page, desc, "failed", str(error))
            return Outcome("failed", f"Replay failed at '{desc}': {error}", recorder.logs,
                           failure_type="test_issue")
        recorder.log(page, desc, "passed")
    note = f" (self-healed {healed} locator(s))" if healed else ""
    return Outcome("passed", "Replay passed" + note, recorder.logs, {**recording, "steps": steps})
