"""AI exploration: an LLM drives the browser step by step to execute a test case,
and every successful step is recorded as a replayable script.

Two flavours share this loop: DOM/accessibility-tree mode (cheap, default) and vision mode
(the screenshot is attached too, and coordinate clicks are allowed as a last resort).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .brain import builtin_values
from .browser import AssertionFailed, Page, StepError
from .browser.locators import accessible_name, build_locators, implicit_role
from .executor import describe, execute
from .llm import LLMClient, LLMError, extract_json
from .recording import StepLog, StepRecorder

SYSTEM = """You are a careful QA automation agent controlling a real Chrome browser to execute ONE test case.
Each turn you get the page snapshot (numbered interactive elements with role and accessible name).
Reply with ONE JSON object only.
Actions:
{"action":"click","index":N}
{"action":"type","index":N,"text":"..."}      use {{name}} placeholders for secrets and test data, never invent credentials
{"action":"select","index":N,"text":"option label"}
{"action":"press","key":"ENTER|TAB|ESCAPE"}
{"action":"navigate","url":"/path or absolute URL"}
{"action":"wait","seconds":1}
{"action":"assert_text","text":"text that must be visible"}
{"action":"assert_url","text":"substring of the URL"}
{"action":"done","verdict":"pass|fail","message":"short reason"}
Rules: assert only text that appears in the page snapshot you were given (content scrolled out of view is \
not there); an empty-state message is correct behaviour when there is no data, unless the case requires data. perform every action the test steps ask for once, even if the screen already looks that way (select the \nrequested view or option anyway), and never repeat it. Do the minimum steps needed; before verdict "pass" add at least one assert_text/assert_url \
that proves the expected result; use verdict "fail" if the app clearly misbehaves or the goal is impossible; \
never leave the application under test and NEVER invent URLs or paths: navigate only to a URL stated in the
test case or shown as a link on the page. If the page looks empty or is still loading, use {"action":"wait"}."""

VISION_ADDENDUM = """
VISION MODE: a screenshot is attached. Prefer numbered elements. Only if no numbered element matches what you
see (e.g. canvas or unlabelled widgets), you may use {"action":"click_xy","x":N,"y":N} with viewport pixel
coordinates from the screenshot. Coordinates are fragile, so use them sparingly."""

MAX_CONSECUTIVE_ERRORS = 3
RISKY_NAME = re.compile(r"\b(send|delete|remove|call|invite|hire|pay|buy|submit|save|create|approve|reject|book|"
                        r"publish|log ?out|sign ?out|dark|light|theme|clock (in|out))\b", re.I)


# Never clicked by the AI on its own, even when data changes are allowed: people, money or secrets.
NEVER_NAME = re.compile(r"\b(call|pay|buy|purchase|hire|log ?out|sign ?out|vault)\b", re.I)  # vault: secrets


def _blocked(kind: str, element: dict | None, guard: str = "read_only") -> str:
    """Why a click is refused ('' = allowed). guard: read_only | careful (data changes allowed) | off."""
    if guard == "off":
        return ""
    if kind == "click_xy":
        return "blind coordinate clicks are not allowed"
    if kind != "click" or element is None:
        return ""
    name = accessible_name(element)
    if not name:
        return "clicking a control with no name is not allowed"
    if NEVER_NAME.search(name):
        return f"'{name[:40]}' reaches people or money; the AI may not click it"
    if guard == "read_only" and RISKY_NAME.search(name):
        return f"'{name[:40]}' could change data or settings; not allowed in read-only testing"
    return ""


@dataclass
class Outcome:
    status: str  # passed | failed | error | skipped
    message: str
    logs: list[StepLog] = field(default_factory=list)
    recording: dict | None = None
    failure_type: str = ""  # product_defect (app misbehaves) | test_issue (automation/LLM problem)


def _render(snap: dict) -> str:
    lines = [f"URL: {snap['url']}", f"Title: {snap['title']}", "Elements:"]
    for e in snap["elements"]:
        role, name = implicit_role(e) or e["tag"], accessible_name(e)
        bits = [f"[{e['i']}] {role}" + (f' "{name}"' if name else "")]
        if e.get("type") and e["type"] not in ("text", ""):
            bits.append(f"type={e['type']}")
        if e.get("placeholder") and e["placeholder"] != name:
            bits.append(f'placeholder="{e["placeholder"]}"')
        if e.get("selected"):
            bits.append("SELECTED")
        if e.get("disabled"):
            bits.append("DISABLED")
        lines.append(" ".join(bits))
    lines.append(f"Visible text (truncated):\n{snap['text']}")
    return "\n".join(lines)


def _prompt(case: dict, secrets: dict, history: list[str], snap: dict, data: dict | None = None) -> str:
    steps = "\n".join(f"- {s}" for s in case.get("steps", []))
    names = ", ".join("{{" + k + "}}" for k in secrets) or "(none)"
    pre = "; ".join(case.get("preconditions") or []) or "(none)"
    merged = {**(case.get("test_data") or {}), **(data or {})}
    values = ", ".join("{{" + k + "}}=" + str(v) for k, v in merged.items()) or "(none)"
    extra = ""
    if case.get("lessons"):
        extra += ("LESSONS LEARNED ON THIS APPLICATION (apply them):\n"
                  + "".join(f"- {x}\n" for x in case["lessons"]))
    if case.get("guide"):
        extra += f"PROJECT GUIDE (always follow it, before the test case):\n{case['guide']}\n"
    if case.get("checks"):
        extra += "\nPROVE ALL OF THESE before done/pass:\n" + "\n".join(f"- {c}" for c in case["checks"])
    if case.get("knowledge"):
        extra += ("\nROUTES THAT WORKED EARLIER in this application (reuse them):\n"
                  + "\n".join(f"- {r}" for r in case["knowledge"]))
    return extra.lstrip("\n") + ("\n\n" if extra else "") + (
        f"TEST CASE: {case['title']} [{case.get('test_type', 'functional')}]\n"
        f"{case.get('description', '')}\nPreconditions: {pre}\n"
        f"Test data (type the {{{{placeholder}}}}, never the literal value): {values}\nSteps:\n{steps}\n"
        f"Expected: {case.get('expected', '')}\nSecret placeholders available: {names}\n\n"
        f"HISTORY:\n{chr(10).join(history) or '(none yet)'}\n\nCURRENT PAGE:\n{_render(snap)}"
    )


def _ask(client: LLMClient, prompt: str, system: str, images: list[bytes] | None = None) -> dict:
    last: Exception | None = None
    for _ in range(2):
        try:
            reply = client.complete(system, prompt, json_mode=True, max_tokens=500, images=images)
            action = extract_json(reply)
            if isinstance(action, dict) and "action" in action:
                return action
        except LLMError as exc:
            last = exc
        prompt += "\n\nYour last reply was not a valid action JSON object. Reply with ONE JSON object."
    raise LLMError(f"Model returned no valid action: {last}")


SUBMIT_NAME = re.compile(r"\b(save|create|add|submit|book|apply|send|confirm|update)\b", re.I)
DELETE_NAME = re.compile(r"\b(delete|remove|discard|cancel (event|booking|leave))\b", re.I)


def _proof_end(recorded: list[dict], data: dict) -> int:
    """Index after the assertion that proved a submitted change (it names this case's own data), else 0."""
    wanted = {str(v).lower() for k, v in data.items() if len(str(v)) > 3 and k not in builtin_values()}
    submitted = False
    for i, step in enumerate(recorded):
        name = (step.get("hint") or {}).get("name", "")
        if step["action"] == "click" and SUBMIT_NAME.search(name):
            submitted = True
        elif submitted and step["action"] == "assert_text":
            text = step.get("text", "").lower()
            if any(v in text for v in wanted) or any("{{" + k.lower() + "}}" in text for k in data
                                                     if k not in builtin_values()):
                return i + 1
    return 0


def explore(
    page: Page,
    client: LLMClient,
    case: dict,
    *,
    base_url: str,
    credentials: dict,
    recorder: StepRecorder,
    max_steps: int = 25,
    data: dict | None = None,
    vision: bool = False,
    guard: str = "off",
    test_prefix: str = "",
) -> Outcome:
    """Run the test case with the LLM in the loop and return the outcome + recording."""
    recorded: list[dict] = []
    history: list[str] = []
    errors = 0
    verified: set[tuple] = set()  # assertions that already held
    repeats = 0
    failed_asserts = 0
    clicks: list = []  # recent click targets, to notice a stuck loop
    system = SYSTEM + (VISION_ADDENDUM if vision else "")
    values = {**credentials, **(data or {})}
    own_data = {**(case.get("test_data") or {}), **(data or {})}
    seen_before = ""  # previous screen: a delete confirmation may no longer show the record's title

    def closed_on_proof() -> Outcome | None:
        end = _proof_end(recorded, own_data)
        if not end:
            return None
        return Outcome("passed", "The saved change was verified; the agent then wandered, so the run was closed "
                       "at that proof.", recorder.logs, {"version": 1, "steps": recorded[:end]})

    def run_step(step: dict, element: dict | None = None, idx: int | None = None) -> bool:
        nonlocal errors, failed_asserts
        desc = describe(step, element)
        try:
            execute(page, step, base_url=base_url, credentials=values, idx=idx)
        except AssertionFailed as exc:
            recorder.log(page, desc, "failed", str(exc))
            failed_asserts += 1
            if failed_asserts > 1:
                raise
            history.append(f"{len(history) + 1}. {desc} -> NOT VISIBLE ({exc}). It may be scrolled out of view "
                           "or worded differently. Assert only text shown in CURRENT PAGE, or finish with fail.")
            return False
        except StepError as exc:
            recorder.log(page, desc, "failed", str(exc))
            history.append(f"{len(history) + 1}. {desc} -> ERROR {exc}")
            errors += 1
            return False
        errors = 0
        if step["action"].startswith("assert"):
            verified.add((step["action"], step.get("text")))
        recorder.log(page, desc, "passed")
        history.append(f"{len(history) + 1}. {desc} -> ok")
        recorded.append(step)
        return True

    def reject(kind: str, why: str) -> bool:
        nonlocal errors
        history.append(f"{len(history) + 1}. {kind} -> ERROR {why}")
        errors += 1
        return errors >= MAX_CONSECUTIVE_ERRORS

    try:
        run_step({"action": "navigate", "url": ""})
        for _ in range(max_steps):
            snap = page.snapshot()
            action = _ask(client, _prompt(case, credentials, history, snap, data), system,
                          [page.screenshot_png()] if vision else None)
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
            element, idx = None, action.get("index")
            if kind == "click_xy":
                if not vision:
                    if reject(kind, "coordinates are only allowed in vision mode"):
                        break
                    continue
                step["fragile"] = True
            elif kind in ("click", "type", "select"):
                element = next((e for e in snap["elements"] if e["i"] == idx), None)
                if element is None:
                    if reject(kind, f"no element with index {idx}"):
                        break
                    continue
                step["locators"] = build_locators(element)
                step["hint"] = {"role": implicit_role(element), "name": accessible_name(element),
                                "tag": element.get("tag", "")}  # lets replay self-heal locally
                # Clicking the data value itself ("Week"): record {{view}}, so other rows click theirs.
                key = next((k for k, v in (data or {}).items() if k not in builtin_values()
                            and str(v).lower() == accessible_name(element).lower()), None)
                if key and implicit_role(element):
                    placeholder = "{{" + key + "}}"
                    step["locators"] = [{"by": "role", "role": implicit_role(element), "name": placeholder}]
                    step.pop("hint")
            if kind in ("click", "click_xy"):
                clicks.append((element or {}).get("label") or (step.get("x"), step.get("y"), idx))
                if len(clicks) >= 4 and len(set(clicks[-4:])) == 1:
                    history.append(f"{len(history) + 1}. STUCK: you clicked the same thing 4 times. Check whether the "
                                   "goal is already reached (assert it or finish), or try something different.")
                if len(clicks) >= 7 and len(set(clicks[-7:])) == 1:
                    break
            else:
                clicks.clear()
            if kind.startswith("assert"):
                key = (kind, step.get("text"))
                if key in verified:  # the agent is re-checking something that already holds
                    repeats += 1
                    history.append(f"{len(history) + 1}. {kind} {step.get('text')!r} -> ALREADY VERIFIED. "
                                   "Do not repeat it; if the expected result is proven, reply with done/pass.")
                    if repeats >= 2:
                        return Outcome("passed", "Expected result verified (the agent kept re-checking the same "
                                       "assertion, so the run was closed as passed).", recorder.logs,
                                       {"version": 1, "steps": recorded})
                    continue
            screen = snap["text"] + " " + " ".join(str(e.get("label", "")) for e in snap["elements"])
            why = _blocked(kind, element, guard)
            if (not why and guard == "careful" and test_prefix and kind == "click" and element
                    and DELETE_NAME.search(accessible_name(element))
                    and test_prefix.lower() not in (screen + seen_before).lower()):
                why = f"only records whose title starts with '{test_prefix}' may be deleted"
            seen_before = screen
            if why:
                if reject(kind, why):
                    break
                continue
            if not run_step(step, element, idx) and errors >= MAX_CONSECUTIVE_ERRORS:
                break
        return closed_on_proof() or Outcome("error", "Agent could not complete the test case (too many errors or steps).",
                       recorder.logs, failure_type="test_issue")
    except AssertionFailed as exc:
        return closed_on_proof() or Outcome("failed", str(exc), recorder.logs, failure_type="product_defect")
    except LLMError as exc:
        return Outcome("error", f"LLM error: {exc}", recorder.logs, failure_type="test_issue")
