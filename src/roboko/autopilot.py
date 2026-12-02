"""One command, whole tester cycle: understand -> design -> test -> audit -> judge readiness."""

from __future__ import annotations

from collections.abc import Callable

from . import services, signoff
from .audits import run_audit
from .db import session_scope
from .runner import create_run, default_page_factory, execute_run


def autopilot(project_id: int, *, say: Callable[[str], None] = print, max_cases: int = 20) -> dict:
    with session_scope() as s:
        project = services.get_project(s, project_id)
        if not project.cases:
            say("No test cases yet: writing a plan and cases from your documents")
            services.generate_plan_for_project(s, project_id)
            services.generate_for_project(s, project_id, max_cases=max_cases)
    say("Testing (cases that change data are skipped unless you allowed it)")
    run_id = create_run(project_id, "auto")
    execute_run(run_id)
    say("Auditing accessibility, performance, security and UI")
    run_audit(project_id, lambda: default_page_factory(True))
    with session_scope() as s:
        verdict = signoff.record(s, project_id, notes=f"autopilot, run {run_id}")
        say(f"Decision: {verdict.decision}")
        return {"run_id": run_id, "decision": verdict.decision}
