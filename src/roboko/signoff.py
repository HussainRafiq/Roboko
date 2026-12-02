"""Exit-criteria evaluation and the go/no-go decision (reporting and sign-off)."""

from __future__ import annotations

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Case, Defect, Project, Result, Run, Signoff
from .defects import OPEN_STATES
from .plan import merged_plan


def _check(name: str, target: str, actual: str, ok: bool) -> dict:
    return {"name": name, "target": target, "actual": actual, "ok": ok}


def evaluate(s: Session, project_id: int, *, uat_approved_by: str = "", check_url: bool = True) -> dict:
    p = s.get(Project, project_id)
    plan = merged_plan(p.plan)
    ec = plan["exit_criteria"]
    cases = [c for c in s.scalars(select(Case).where(Case.project_id == project_id)) if c.enabled]
    runs = list(s.scalars(select(Run).where(Run.project_id == project_id, Run.status == "done")))
    results = list(s.scalars(select(Result).join(Run).where(Run.project_id == project_id).order_by(Result.id)))
    excluded = (p.plan or {}).get("excluded_runs") or {}
    results = [r for r in results if str(r.run_id) not in excluded]
    latest = {r.case_id: r for r in results if r.status != "skipped"}  # most recent result per case
    defects = list(s.scalars(select(Defect).where(Defect.project_id == project_id)))
    open_d = [d for d in defects if d.status in OPEN_STATES]
    out: list[dict] = []

    if check_url and p.base_url:  # entry criterion
        try:
            ok = httpx.get(p.base_url, follow_redirects=True, timeout=15).status_code < 500
        except httpx.HTTPError:
            ok = False
        out.append(_check("Entry: environment reachable", "HTTP < 500", "reachable" if ok else "unreachable", ok))

    executed = sum(c.id in latest for c in cases)
    pct = round(100 * executed / len(cases), 1) if cases else 0.0
    out.append(_check("Cases executed", f">= {ec['min_executed_pct']}%", f"{pct}% ({executed}/{len(cases)})",
                      bool(cases) and pct >= ec["min_executed_pct"]))
    passed = sum(latest[c.id].status == "passed" for c in cases if c.id in latest)
    rate = round(100 * passed / executed, 1) if executed else 0.0
    out.append(_check("Pass rate", f">= {ec['min_pass_rate']}%", f"{rate}%", executed > 0 and rate >= ec["min_pass_rate"]))
    if ec["all_high_priority_pass"]:
        bad = [c.title for c in cases if c.priority == "high" and (c.id not in latest or latest[c.id].status != "passed")]
        out.append(_check("High-priority cases pass", "all", "all pass" if not bad else f"{len(bad)} not passing", not bad))
    for sev, key in (("critical", "max_open_critical"), ("major", "max_open_major")):
        n = sum(d.severity == sev for d in open_d)
        out.append(_check(f"Open {sev} defects", f"<= {ec[key]}", str(n), n <= ec[key]))
    done_browsers = {r.browser for r in runs if r.mode != "audit"}
    missing = [b for b in plan["browsers"] if b not in done_browsers]
    out.append(_check("Browser coverage", ", ".join(plan["browsers"]),
                      "covered" if not missing else f"missing {', '.join(missing)}", not missing))
    audit_runs = any(r.mode == "audit" for r in runs)
    missing_audit = [] if audit_runs else list(ec["required_audits"])
    out.append(_check("Audits (a11y, perf, security, UI)", "run at least once",
                      "done" if audit_runs else "not run", not missing_audit))
    if ec["require_uat"]:
        approver = uat_approved_by or _last_uat(s, project_id)
        out.append(_check("UAT approval", "approved by business", approver or "pending", bool(approver)))
    return {"decision": "GO" if all(c["ok"] for c in out) else "NO-GO", "criteria": out,
            "open_defects": len(open_d), "uat_approved_by": uat_approved_by or _last_uat(s, project_id)}


def _last_uat(s: Session, project_id: int) -> str:
    row = s.scalar(select(Signoff).where(Signoff.project_id == project_id, Signoff.uat_approved_by != "")
                   .order_by(Signoff.id.desc()))
    return row.uat_approved_by if row else ""


def record(s: Session, project_id: int, *, uat_approved_by: str = "", notes: str = "",
           check_url: bool = True) -> Signoff:
    verdict = evaluate(s, project_id, uat_approved_by=uat_approved_by, check_url=check_url)
    row = Signoff(project_id=project_id, decision=verdict["decision"], criteria=verdict["criteria"],
                  uat_approved_by=uat_approved_by, notes=notes)
    s.add(row)
    s.flush()
    return row
