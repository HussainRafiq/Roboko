"""Build ordered, resilient locator candidates for a snapshot element.

Order: test id, stable id, accessibility role+name (how users and screen readers see the page),
then attribute/text/href fallbacks. Role+name locators survive CSS refactors.
"""

from __future__ import annotations

import re

# Generated ids change between sessions: long numbers, uuids, Flutter semantics nodes, React useId.
_DYNAMIC_ID = re.compile(r"\d{4,}|[0-9a-f]{8}-[0-9a-f]{4}|^flt-|^:r\w*:$")
_TEXT_LIKE = {"", "text", "email", "search", "tel", "url", "password", "number"}


def _css(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _xpath_literal(value: str) -> str:
    if '"' not in value:
        return f'"{value}"'
    if "'" not in value:
        return f"'{value}'"
    return "concat(" + ", '\"', ".join(f'"{part}"' for part in value.split('"')) + ")"


def implicit_role(el: dict) -> str:
    """ARIA role (explicit or implied by the tag), mirroring the browser-side helper."""
    if el.get("role"):
        return el["role"]
    tag, kind = el.get("tag", ""), (el.get("type") or "text").lower()
    if tag == "a":
        return "link" if el.get("href") else ""
    if tag in ("button", "summary"):
        return "button"
    if tag == "select":
        return "combobox"
    if tag == "textarea":
        return "textbox"
    if tag == "input":
        if kind in ("checkbox", "radio"):
            return kind
        if kind in ("submit", "button", "reset", "image"):
            return "button"
        return "textbox" if kind in _TEXT_LIKE else ""
    return ""


def accessible_name(el: dict) -> str:
    if el.get("label"):
        return " ".join(el["label"].split())
    if el.get("aria"):
        return el["aria"].strip()
    if el.get("tag") in ("a", "button", "summary"):
        return " ".join((el.get("text") or "").split())
    return (el.get("placeholder") or el.get("name") or "").strip()


def build_locators(el: dict) -> list[dict]:
    tag = el.get("tag", "*")
    out: list[dict] = []

    def add(by: str, value: str | None = None, **extra) -> None:
        loc = {"by": by, **({"value": value} if value is not None else {}), **extra}
        if loc not in out:
            out.append(loc)

    if el.get("testid"):
        add("css", f'[data-testid="{_css(el["testid"])}"]')
    if el.get("id") and not _DYNAMIC_ID.search(el["id"]):
        add("css", f'[id="{_css(el["id"])}"]')
    role, name = implicit_role(el), accessible_name(el)
    if role and name:
        add("role", role=role, name=name)
    if el.get("name"):
        add("css", f'{tag}[name="{_css(el["name"])}"]')
    if el.get("aria"):
        add("css", f'{tag}[aria-label="{_css(el["aria"])}"]')
    if el.get("placeholder"):
        add("css", f'{tag}[placeholder="{_css(el["placeholder"])}"]')
    text = (el.get("text") or "").strip()
    if text and tag in {"a", "button", "label", "summary", "span", "div"}:
        add("xpath", f"//{tag}[normalize-space()={_xpath_literal(text)}]")
    if el.get("href"):
        add("css", f'a[href="{_css(el["href"])}"]')
    return out
