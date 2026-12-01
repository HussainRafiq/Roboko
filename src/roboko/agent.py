"""AI exploration: an LLM drives the browser step by step to execute a test case,
and every successful step is recorded as a replayable script."""

from __future__ import annotations

from dataclasses import dataclass, field

from .browser import AssertionFailed, Page, StepError
from .browser.locators import build_locators
from .executor import describe, execute
from .llm import LLMClient, LLMError, extract_json
from .recording import StepLog, StepRecorder

SYSTEM = """You are a careful QA automation agent controlling a real Chrome browser to execute ONE test case.
Each turn you get the page snapshot (numbered interactive elements). Reply with ONE JSON object only.
Actions:
{"action":"click","index":N}
{"action":"type","index":N,"text":"..."}      use {{name}} placeholders for secrets, never invent credentials
{"action":"select","index":N,"text":"option label"}
{"action":"press","key":"ENTER|TAB|ESCAPE"}
{"action":"navigate","url":"/path or absolute URL"}
{"action":"wait","seconds":1}
{"action":"assert_text","text":"text that must be visible"}
{"action":"assert_url","text":"substring of the URL"}
{"action":"done","verdict":"pass|fail","message":"short reason"}
Rules: do the minimum steps needed; before verdict "pass" add at least one assert_text/assert_url \
that proves the expected result; use verdict "fail" if the app clearly misbehaves or the goal is impossible; \
never leave the application under test."""

MAX_CONSECUTIVE_ERRORS = 3


@dataclass
class Outcome:
    status: str  # passed | failed | error
    message: str
    logs: list[StepLog] = field(default_factory=list)
    recording: dict | None = None
    failure_type: str = ""  # product_defect (app misbehaves) | test_issue (automation/LLM problem)


def _render(snap: dict) -> str:
    lines = [f"URL: {snap['url']}", f"Title: {snap['title']}", "Elements:"]
    for e in snap["elements"]:
        bits = [f"[{e['i']}] {e['tag']}" + (f"({e['type']})" if e.get("type") else "")]
        for key in ("text", "name", "placeholder", "aria"):
            if e.get(key):
                bits.append(f'{key}="{e[key]}"')
        if e.get("disabled"):
            bits.append("DISABLED")
        lines.append(" ".join(bits))
    lines.append(f"Visible text (truncated):\n{snap['text']}")
    return "\n".join(lines)


def _prompt(case: dict, creds: dict, history: list[str], snap: dict) -> str:
    steps = "\n".join(f"- {s}" for s in case.get("steps", []))
    secrets = ", ".join("{{" + k + "}}" for k in creds) or "(none)"
    pre = "; ".join(case.get("preconditions") or []) or "(none)"
    data = ", ".join(f"{k}={v}" for k, v in (case.get("test_data") or {}).items()) or "(none)"
    return (
        f"TEST CASE: {case['title']} [{case.get('test_type', 'functional')}]\n"
        f"{case.get('description', '')}\nPreconditions: {pre}\nTest data: {data}\nSteps:\n{steps}\n"
        f"Expected: {case.get('expected', '')}\nSecret placeholders available: {secrets}\n\n"
        f"HISTORY:\n{chr(10).join(history) or '(none yet)'}\n\nCURRENT PAGE:\n{_render(snap)}"
    )


def _ask(client: LLMClient, prompt: str) -> dict:
    last: Exception | None = None
    for _ in range(2):
        try:
            action = extract_json(client.complete(SYSTEM, prompt, json_mode=True, max_tokens=500))
            if isinstance(action, dict) and "action" in action:
                return action
        except LLMError as exc:
            last = exc
        prompt += "\n\nYour last reply was not a valid action JSON object. Reply with ONE JSON object."
    raise LLMError(f"Model returned no valid action: {last}")


def explore(
    page: Page,
    client: LLMClient,
    case: dict,
    *,
    base_url: str,
    credentials: dict,
    recorder: StepRecorder,
    max_steps: int = 25,
) -> Outcome:
    """Run the test case with the LLM in the loop and return the outcome + recording."""
    recorded: list[dict] = []
    history: list[str] = []
    errors = 0

    def run_step(step: dict, element: dict | None = None, idx: int | None = None) -> bool:
        nonlocal errors
        desc = describe(step, element)
        try:
            execute(page, step, base_url=base_url, credentials=credentials, idx=idx)
        except AssertionFailed as exc:
            recorder.log(page, desc, "failed", str(exc))
            raise
        except StepError as exc:
            recorder.log(page, desc, "failed", str(exc))
            history.append(f"{len(history) + 1}. {desc} -> ERROR {exc}")
            errors += 1
            return False
        errors = 0
        recorder.log(page, desc, "passed")
        history.append(f"{len(history) + 1}. {desc} -> ok")
        recorded.append(step)
        return True

    try:
        run_step({"action": "navigate", "url": ""})
        for _ in range(max_steps):
            snap = page.snapshot()
            action = _ask(client, _prompt(case, credentials, history, snap))
            kind = action["action"]
            if kind == "done":
                passed = str(action.get("verdict", "")).lower() == "pass"
                has_assert = any(s["action"].startswith("assert") for s in recorded)
                note = "" if has_assert or not passed else " (warning: no assertion recorded)"
                return Outcome(
                    "passed" if passed else "failed",
                    str(action.get("message", "")) + note,
                    recorder.logs,
                    {"version": 1, "steps": recorded} if passed else None,
                    "" if passed else "product_defect",
                )
            step = {k: v for k, v in action.items() if k not in ("index", "reason", "verdict")}
            element = None
            idx = action.get("index")
            if kind in ("click", "type", "select"):
                element = next((e for e in snap["elements"] if e["i"] == idx), None)
                if element is None:
                    history.append(f"{len(history) + 1}. {kind} -> ERROR no element with index {idx}")
                    errors += 1
                    if errors >= MAX_CONSECUTIVE_ERRORS:
                        break
                    continue
                step["locators"] = build_locators(element)
            if not run_step(step, element, idx) and errors >= MAX_CONSECUTIVE_ERRORS:
                break
        return Outcome("error", "Agent could not complete the test case (too many errors or steps).",
                       recorder.logs, failure_type="test_issue")
    except AssertionFailed as exc:
        return Outcome("failed", str(exc), recorder.logs, failure_type="product_defect")
    except LLMError as exc:
        return Outcome("error", f"LLM error: {exc}", recorder.logs, failure_type="test_issue")
