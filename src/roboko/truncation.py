"""Cut-off text check. Truncation is only a defect when the user cannot read the full text:
each candidate is hovered first, and a tooltip (drawn or native `title`) clears it.

It works from screenshots, so it also covers canvas apps (Flutter) where the DOM cannot show clipping.
"""

from __future__ import annotations

from .audits.base import Finding
from .browser import BrowserInspector, Page
from .llm import LLMClient, extract_json

FIND_SYSTEM = """You inspect a screenshot of a web app. List ONLY text that is visibly cut off: ending in an
ellipsis because it did not fit, or clipped mid-word by its container. Do not list intentional "..." menus,
loading text, or long previews in message/table lists. Reply JSON:
{"items":[{"text":"visible part","x":int,"y":int}]} with pixel coordinates of the text's centre. Empty if none."""

HOVER_SYSTEM = """The mouse is hovering over text that was cut off. Is the COMPLETE text now readable anywhere
on screen (tooltip, popover or expanded label)? Reply JSON: {"revealed":bool}. If unsure, false."""

TITLE_JS = """let e = document.elementFromPoint(arguments[0], arguments[1]);
while (e) { if (e.title) return e.title; e = e.parentElement; } return '';"""

MAX_ITEMS = 3


def find_unreadable_text(client: LLMClient, page: Page) -> list[Finding]:
    """Best effort: any failure means "nothing to report", never a made-up defect."""
    try:
        reply = client.complete(FIND_SYSTEM, "List cut-off text.", json_mode=True, max_tokens=1500,
                                images=[page.screenshot_png()])
        items = extract_json(reply)["items"][:MAX_ITEMS]
        url = page.current_url()
        findings = []
        for item in items:
            text, x, y = str(item["text"]).strip(), int(item["x"]), int(item["y"])
            if isinstance(page, BrowserInspector) and page.evaluate(TITLE_JS, x, y):
                continue  # native tooltip: not visible in screenshots, but the user gets the full text
            page.hover_at(x, y)
            seen = extract_json(client.complete(
                HOVER_SYSTEM, f"Cut-off text: {text}", json_mode=True, max_tokens=1000,
                images=[page.screenshot_png()]))
            if seen.get("revealed") is False:
                findings.append(Finding("ui", f"cut-off-text:{text[:60]}", "minor", url,
                                        f'Text is cut off and hover does not show it: "{text}"'))
        return findings
    except Exception:
        return []
