"""Keyword-driven testing: plain, readable scripts that compile to recorded steps (no AI needed).

    Open "/login"
    Type "{{username}}" into textbox "Username"
    Type "{{password}}" into textbox "Password"
    Click button "Login"
    Expect text "You logged into a secure area"
    Expect url contains "/secure"

Gherkin lines work too: a leading Given/When/Then/And/But and "I"/"the" are ignored.
"""

from __future__ import annotations

import re

from .browser.locators import build_locators

ROLE_WORDS = {
    "button": "button", "link": "link", "checkbox": "checkbox", "radio": "radio", "tab": "tab",
    "menuitem": "menuitem", "textbox": "textbox", "field": "textbox", "input": "textbox",
    "textarea": "textbox", "dropdown": "combobox", "combobox": "combobox", "select": "combobox",
}
TAG_FOR_ROLE = {"button": "button", "link": "a", "textbox": "input", "combobox": "select",
                "checkbox": "input", "radio": "input"}
_ROLE = "|".join(ROLE_WORDS)
_Q = r'"([^"]*)"'
_PREFIX = re.compile(r"^(?:(?:given|when|then|and|but)\s+)?(?:i\s+)?(?:(?:will|can|should)\s+)?(?:the\s+)?",
                     re.IGNORECASE)

PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(rf"^(?:open|go to|navigate to|visit)\s*(?:the\s+)?(?:page\s+)?{_Q}?$", re.I), "open"),
    (re.compile(rf"^click(?:s)?(?: on)?\s+(?:the\s+)?({_ROLE})\s+{_Q}$", re.I), "click"),
    (re.compile(rf"^(?:type|enter|fill)(?:s)?\s+{_Q}\s+(?:into|in)\s+(?:the\s+)?({_ROLE})\s+{_Q}$", re.I), "type"),
    (re.compile(rf"^(?:select|choose)(?:s)?\s+{_Q}\s+(?:from|in)\s+(?:the\s+)?({_ROLE})\s+{_Q}$", re.I), "select"),
    (re.compile(r"^press(?:es)?\s+(\w+)$", re.I), "press"),
    (re.compile(r"^wait(?:s)?(?: for)?\s+(\d+(?:\.\d+)?)", re.I), "wait"),
    (re.compile(rf"^(?:expect|verify|see|should see|assert)(?:s)?\s+(?:that\s+)?(?:the\s+)?text\s+{_Q}$", re.I), "text"),
    (re.compile(rf"^(?:expect|verify|see|should see|assert)(?:s)?\s+{_Q}$", re.I), "text"),
    (re.compile(rf"^(?:expect|verify|assert)(?:s)?\s+(?:the\s+)?url\s+contains\s+{_Q}$", re.I), "url"),
    (re.compile(rf"^(?:expect|verify|assert)(?:s)?\s+(?:the\s+)?title\s+(?:contains\s+)?{_Q}$", re.I), "title"),
]


class KeywordError(ValueError):
    pass


def _target(role_word: str, name: str) -> dict:
    role = ROLE_WORDS[role_word.lower()]
    el = {"tag": TAG_FOR_ROLE.get(role, "div"), "role": role, "label": name, "aria": "",
          "text": name if role in ("button", "link") else "",
          "placeholder": name if role == "textbox" else "",
          "href": "x" if role == "link" else ""}
    return {"locators": build_locators(el), "hint": {"role": role, "name": name, "tag": ""}}


def parse_line(line: str) -> dict | None:
    """One keyword line -> a recorded step, or None if it is not a keyword line."""
    text = _PREFIX.sub("", line.strip().rstrip("."), count=1).strip()
    for pattern, kind in PATTERNS:
        m = pattern.match(text)
        if not m:
            continue
        g = m.groups()
        if kind == "open":
            return {"action": "navigate", "url": g[0] or ""}
        if kind == "click":
            return {"action": "click", **_target(g[0], g[1])}
        if kind == "type":
            return {"action": "type", "text": g[0], **_target(g[1], g[2])}
        if kind == "select":
            return {"action": "select", "text": g[0], **_target(g[1], g[2])}
        if kind == "press":
            return {"action": "press", "key": g[0].upper()}
        if kind == "wait":
            return {"action": "wait", "seconds": float(g[0])}
        if kind == "text":
            return {"action": "assert_text", "text": g[0]}
        if kind == "url":
            return {"action": "assert_url", "text": g[0]}
        if kind == "title":
            return {"action": "assert_title", "text": g[0]}
    return None


def parse_keywords(script: str) -> dict:
    """Compile a whole script into a recording; raises KeywordError listing unparseable lines."""
    steps, bad = [], []
    for raw in script.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        step = parse_line(line)
        (steps if step else bad).append(step or line)
    if bad:
        raise KeywordError("Cannot parse keyword line(s): " + "; ".join(bad))
    if not steps:
        raise KeywordError("Keyword script is empty")
    if steps[0]["action"] != "navigate":
        steps.insert(0, {"action": "navigate", "url": ""})
    return {"version": 1, "source": "keywords", "steps": steps}
