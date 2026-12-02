"""Executes one recorded step on a `Page`. Shared by AI exploration and replay."""

from __future__ import annotations

import re
import time
from urllib.parse import urljoin

from .browser import AssertionFailed, Page, StepError

_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
ASSERT_WAIT = 10.0


def substitute(text: str, credentials: dict) -> str:
    """Replace {{name}} with credentials[name]; the LLM only ever sees the placeholder."""
    return _PLACEHOLDER.sub(lambda m: str(credentials.get(m.group(1), m.group(0))), text or "")


def _poll(predicate, timeout: float) -> bool:
    deadline = time.time() + timeout
    while True:
        if predicate():
            return True
        if time.time() > deadline:
            return False
        time.sleep(0.25)


def execute(page: Page, step: dict, *, base_url: str, credentials: dict, idx: int | None = None):
    action = step["action"]
    locators = [{k: substitute(v, credentials) if k in ("name", "value") else v for k, v in loc.items()}
                for loc in step.get("locators", [])]
    target = {"idx": idx, "locators": locators}
    text = substitute(step.get("text", ""), credentials)

    if action == "navigate":
        page.goto(urljoin(base_url, step.get("url", "")))
    elif action == "click":
        page.click(target)
    elif action == "click_xy":  # vision last resort: fragile, flagged in the recording
        page.click_at(int(step["x"]), int(step["y"]))
    elif action == "type":
        page.type_text(target, text)
    elif action == "select":
        page.select(target, text)
    elif action == "press":
        page.press(step.get("key", "ENTER"))
    elif action == "wait":
        page.wait_until_stable()
        time.sleep(min(float(step.get("seconds", 1)), 10))
    elif action == "assert_text":
        needle = text.lower()
        if not _poll(lambda: needle in page.visible_text().lower(), ASSERT_WAIT):
            seen = " ".join(page.visible_text().split())[:160]
            raise AssertionFailed(f"Expected text not visible: {text!r}. Page shows: {seen!r}")
    elif action == "assert_title":
        needle = text.lower()
        if not _poll(lambda: needle in page.snapshot()["title"].lower(), ASSERT_WAIT):
            raise AssertionFailed(f"Page title does not contain {text!r}")
    elif action == "assert_url":
        if not _poll(lambda: text in page.current_url(), ASSERT_WAIT):
            raise AssertionFailed(f"URL {page.current_url()!r} does not contain {text!r}")
    else:
        raise StepError(f"Unknown action {action!r}")


def describe(step: dict, element: dict | None = None) -> str:
    """Human-readable, secret-free description for logs and reports."""
    a = step["action"]
    label = ""
    if element:
        label = f' [{element.get("tag")}] "{element.get("label") or element.get("text") or element.get("name") or element.get("placeholder") or ""}"'
    if a in ("type", "select", "assert_text", "assert_url", "assert_title"):
        return f'{a}{label} "{step.get("text", "")}"'
    if a == "navigate":
        return f'navigate {step.get("url") or "(base url)"}'
    if a == "click_xy":
        return f'click at ({step.get("x")}, {step.get("y")}) [coordinate: fragile]'
    if a == "press":
        return f'press {step.get("key")}'
    return f"{a}{label}"
