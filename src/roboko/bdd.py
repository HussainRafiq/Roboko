"""Behaviour-driven development: export cases as Gherkin, import .feature files as cases.

Scenario Outline + Examples become data-driven rows. If every When/Then line is a known keyword
the scenario runs deterministically (no AI); otherwise the AI agent executes the plain-English steps.
"""

from __future__ import annotations

import re

from .keywords import parse_line

_STEP = re.compile(r"^(given|when|then|and|but)\s+(.*)$", re.I)
_HEADERS = ("scenario outline:", "scenario template:", "scenario:", "example:")


def _angle(text: str, outline: bool) -> str:
    return re.sub(r"\{\{(\w+)\}\}", r"<\1>", text) if outline else text


def _placeholders(text: str) -> str:
    return re.sub(r"<(\w+)>", r"{{\1}}", text)


def to_gherkin(case: dict) -> str:
    outline = bool(case.get("data_sets"))
    lines = [f"Feature: {case.get('requirement_ref') or case['title']}", "",
             f"  {'Scenario Outline' if outline else 'Scenario'}: {case['title']}"]
    for i, pre in enumerate(case.get("preconditions") or []):
        lines.append(f"    {'Given' if i == 0 else 'And'} {pre}")
    for i, step in enumerate(case.get("steps") or []):
        lines.append(f"    {'When' if i == 0 else 'And'} {_angle(step, outline)}")
    if case.get("expected"):
        lines.append(f"    Then {_angle(case['expected'], outline)}")
    rows = case.get("data_sets") or []
    if rows:
        keys = list(rows[0])
        lines += ["", "    Examples:", "      | " + " | ".join(keys) + " |"]
        lines += ["      | " + " | ".join(str(r.get(k, "")) for k in keys) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def from_gherkin(text: str) -> list[dict]:
    """Case dicts: title, preconditions, steps, expected, data_sets, keywords, requirement_ref."""
    feature, scenarios, cur, section, header = "", [], None, "", None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "@")):
            continue
        low = line.lower()
        if low.startswith("feature:"):
            feature = line.split(":", 1)[1].strip()
        elif low.startswith(_HEADERS):
            cur = {"title": line.split(":", 1)[1].strip(), "given": [], "when": [], "then": [],
                   "data_sets": [], "requirement_ref": feature}
            scenarios.append(cur)
            section, header = "", None
        elif cur is None:
            continue
        elif low.startswith(("examples:", "scenarios:")):
            section, header = "examples", None
        elif section == "examples" and line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if header is None:
                header = cells
            else:
                cur["data_sets"].append(dict(zip(header, cells, strict=False)))
        elif (m := _STEP.match(line)):
            word = m.group(1).lower()
            section = section if word in ("and", "but") and section in ("given", "when", "then") else word
            cur[section if section in ("given", "when", "then") else "when"].append(_placeholders(m.group(2)))
    return [_to_case(s) for s in scenarios]


def _to_case(s: dict) -> dict:
    actions = s["when"] + s["then"]
    runnable = bool(actions) and all(parse_line(x) for x in actions)
    keywords = ""
    if runnable:  # Given lines that are keywords (e.g. 'I open "/login"') join the script
        keywords = "\n".join([g for g in s["given"] if parse_line(g)] + actions)
    return {"title": s["title"], "preconditions": s["given"], "steps": s["when"],
            "expected": "; ".join(s["then"]), "data_sets": s["data_sets"],
            "requirement_ref": s["requirement_ref"], "keywords": keywords}
