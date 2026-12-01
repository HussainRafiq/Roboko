"""Turn a failed result into a QA-style bug report (deterministic: no LLM, always available)."""

from __future__ import annotations

SEVERITY_BY_PRIORITY = {"high": "major", "medium": "minor", "low": "trivial"}


def build_defect(case: dict, outcome, base_url: str) -> dict | None:
    """Only genuine product failures become defects; automation problems do not."""
    if outcome.status != "failed" or outcome.failure_type != "product_defect":
        return None
    passed = [log.description for log in outcome.logs if log.status == "passed"]
    failing = next((log for log in outcome.logs if log.status == "failed"), None)
    shots = [log.screenshot for log in outcome.logs if log.screenshot]
    return {
        "title": f"{case['title']}: {outcome.message}"[:160],
        "severity": SEVERITY_BY_PRIORITY.get(case.get("priority", "medium"), "minor"),
        "environment": f"Chrome (Selenium), {base_url}",
        "preconditions": case.get("preconditions") or [],
        "steps_to_reproduce": passed + ([failing.description] if failing else []),
        "expected": case.get("expected", ""),
        "actual": outcome.message,
        "requirement_ref": case.get("requirement_ref", ""),
        "evidence": shots[-1] if shots else "",
    }
