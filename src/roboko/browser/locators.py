"""Build ordered, resilient locator candidates for a snapshot element."""

from __future__ import annotations

import re

_DYNAMIC_ID = re.compile(r"\d{4,}|[0-9a-f]{8}-[0-9a-f]{4}")


def _css(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _xpath_literal(value: str) -> str:
    if '"' not in value:
        return f'"{value}"'
    if "'" not in value:
        return f"'{value}'"
    return "concat(" + ", '\"', ".join(f'"{part}"' for part in value.split('"')) + ")"


def build_locators(el: dict) -> list[dict]:
    """Most stable first: test id, id, name, aria-label, placeholder, visible text, href."""
    tag = el.get("tag", "*")
    out: list[dict] = []

    def add(by: str, value: str) -> None:
        loc = {"by": by, "value": value}
        if loc not in out:
            out.append(loc)

    if el.get("testid"):
        add("css", f'[data-testid="{_css(el["testid"])}"]')
    if el.get("id") and not _DYNAMIC_ID.search(el["id"]):
        add("css", f'[id="{_css(el["id"])}"]')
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
