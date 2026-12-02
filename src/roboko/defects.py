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


# ---- lifecycle: open -> closed (a later pass = automatic retest) -> reopened -----------------

OPEN_STATES = ("open", "reopened")


def _latest(s, project_id: int, fingerprint: str):
    from sqlalchemy import select

    from .db import Defect

    return s.scalar(select(Defect).where(Defect.project_id == project_id, Defect.fingerprint == fingerprint)
                    .order_by(Defect.id.desc()))


def _open_or_reopen(s, project_id: int, fingerprint: str, **fields):
    from .db import Defect

    existing = _latest(s, project_id, fingerprint)
    if existing and existing.status in OPEN_STATES:
        existing.report = fields.get("report", existing.report)  # still failing: refresh evidence, no duplicate
        return existing
    if existing:  # was closed and it is back: regression
        existing.status, existing.closed_at = "reopened", None
        existing.reopen_count += 1
        existing.report = fields.get("report", existing.report)
        return existing
    defect = Defect(project_id=project_id, fingerprint=fingerprint, **fields)
    s.add(defect)
    return defect


def _close(s, project_id: int, fingerprint: str) -> None:
    from .db import utcnow

    existing = _latest(s, project_id, fingerprint)
    if existing and existing.status in OPEN_STATES:
        existing.status, existing.closed_at = "closed", utcnow()


def sync_test_defect(s, project_id: int, case_id: int, status: str, report: dict | None,
                     variant: str = "") -> None:
    """Failing product defect -> open/reopen. Passing retest -> close."""
    fingerprint = f"case:{case_id}" + (f":{variant}" if variant else "")
    if status == "failed" and report:
        _open_or_reopen(s, project_id, fingerprint, case_id=case_id, source="test", category="functional",
                        title=report["title"], severity=report["severity"], report=report)
    elif status == "passed":
        _close(s, project_id, fingerprint)


def sync_audit_defects(s, project_id: int, audited_urls: list[str], findings: list) -> None:
    """Findings become defects; defects for audited pages that no longer reproduce are closed."""
    from sqlalchemy import select

    from .db import Defect

    current = set()
    for f in findings:
        current.add(f.fingerprint)
        _open_or_reopen(
            s, project_id, f.fingerprint, source="audit", category=f.category,
            title=f"[{f.category}] {f.message}"[:300], severity=f.severity,
            report={"title": f.message, "severity": f.severity, "category": f.category, "rule": f.rule,
                    "url": f.url, "evidence": f.evidence, "actual": f.message,
                    "expected": f"No '{f.rule}' issue", "steps_to_reproduce": [f"Open {f.url}"]},
        )
    rows = s.scalars(select(Defect).where(Defect.project_id == project_id, Defect.source == "audit",
                                          Defect.status.in_(OPEN_STATES)))
    for d in rows:
        if d.fingerprint not in current and any(d.fingerprint.endswith(f":{u}") for u in audited_urls):
            _close(s, project_id, d.fingerprint)


def report_finding(s, project_id: int, finding) -> None:
    """Track something noticed on screen during a test run (not part of a page audit)."""
    _open_or_reopen(
        s, project_id, f"ui:{finding.rule}", source="ui", category=finding.category,
        title=finding.message[:300], severity=finding.severity,
        report={"title": finding.message, "severity": finding.severity, "url": finding.url,
                "actual": finding.message, "expected": "Full text is readable, directly or on hover",
                "steps_to_reproduce": [f"Open {finding.url}", "Hover the cut-off text"]},
    )
    s.flush()
