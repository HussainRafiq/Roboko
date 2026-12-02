"""Orchestrates a test run. Depends on abstractions (Page, LLMClient, Approach) injected or registered."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass

from . import config
from .agent import Outcome
from .approaches import APPROACHES, CaseContext
from .browser import Page
from .db import Case, Project, Result, Run, session_scope, utcnow
from .defects import build_defect, sync_test_defect
from .llm import LLMClient, LLMRouter, build_router, resolve
from .plan import merged_plan
from .recording import StepRecorder
from .strategy import MODES, ladder

# What each approach is called in results/reports (legacy `mode` column).
MODE_OF = {"replay": "replay", "keyword": "replay", "agent_dom": "explore", "agent_vision": "explore",
           "api": "api"}
SAVES_RECORDING = ("replay", "agent_dom", "agent_vision")


def _browser_died(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(k in text for k in ("invalid session id", "no such window", "disconnected",
                                   "not reachable", "target window already closed", "session deleted"))


def _first_line(exc: Exception) -> str:
    lines = str(exc).strip().splitlines()
    return f"{type(exc).__name__}: {(lines[0] if lines else '')[:300]}"


def default_page_factory(headless: bool = True, browser: str = "chrome", viewport: str = "") -> Page:
    from .browser.selenium_page import SeleniumPage, make_browser

    window = viewport.lower().replace("x", ",") if viewport else "1366,900"
    return SeleniumPage(make_browser(browser, headless=headless, window=window))


@dataclass
class RunnerDeps:
    page_factory: Callable[[], Page]
    client_factory: Callable[[dict], LLMClient | LLMRouter] = build_router


def create_run(project_id: int, mode: str = "auto", *, browser: str = "chrome", viewport: str = "") -> int:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    with session_scope() as s:
        if s.get(Project, project_id) is None:
            raise LookupError(f"Project {project_id} not found")
        run = Run(project_id=project_id, mode=mode, status="queued", browser=browser, viewport=viewport)
        s.add(run)
        s.flush()
        return run.id


def _case_dict(c: Case) -> dict:
    return {"title": c.title, "description": c.description, "steps": c.steps, "expected": c.expected,
            "test_type": c.test_type, "preconditions": c.preconditions, "test_data": c.test_data,
            "priority": c.priority, "requirement_ref": c.requirement_ref, "approach": c.approach,
            "approach_reason": c.approach_reason, "api_spec": c.api_spec, "keywords": c.keywords,
            "data_sets": c.data_sets}


def select_case_ids(project_id: int, *, test_type: str | None = None,
                    priority: str | None = None) -> list[int] | None:
    """Ids of enabled cases matching the filters (None = no filter, run everything)."""
    if not test_type and not priority:
        return None
    with session_scope() as s:
        cases = s.get(Project, project_id).cases
        return [c.id for c in cases if c.enabled
                and (not test_type or c.test_type == test_type)
                and (not priority or c.priority == priority)]


def _run_row(page: Page, case: Case, project: Project, run: Run, deps: RunnerDeps, heal: bool,
             target_url: str, row: dict, clients: dict, row_no: int = 0) -> tuple[Outcome, str, str]:
    """Run one data row through the approach ladder. Returns (outcome, approach, mode)."""
    plan = merged_plan(project.plan)
    creds = {**(project.credentials or {}), **plan["roles"].get((case.test_data or {}).get("role", ""), {})}
    case_info = _case_dict(case)
    names = ladder(case_info, mode=run.mode, heal=heal, has_recording=bool(case.recording),
                   vision_fallback=plan.get("approaches", {}).get("vision_fallback", True))
    if not names:
        return Outcome("skipped", "No recording yet; run in explore/auto mode first."), "replay", "replay"

    def get_client(role: str) -> LLMClient:
        clients.setdefault("router", deps.client_factory(project.llm or {}))
        return resolve(clients["router"], role)

    folder = f"case_{case.id}" + (f"_row{row_no}" if row_no else "")  # data rows keep their own evidence
    shot_dir = config.data_dir() / "runs" / str(run.id) / folder
    rel = f"runs/{run.id}/{folder}"
    outcome, used = Outcome("error", "nothing ran", failure_type="test_issue"), names[0]
    for attempt, name in enumerate(names):
        used = name
        page.reset()
        ctx = CaseContext(page=page, case=case_info, base_url=target_url, credentials=creds, data=row,
                          recording=case.recording, get_client=get_client,
                          new_recorder=lambda: StepRecorder(shot_dir, rel))
        outcome = APPROACHES[name].run(ctx)
        if (name == "agent_dom" and outcome.status == "failed" and outcome.failure_type == "product_defect"
                and "agent_vision" in names[attempt + 1:] and plan["approaches"].get("second_opinion", True)):
            outcome.message = f"AI verdict (unconfirmed): {outcome.message}"  # one AI's "fail" is not yet a bug
            continue
        if used == "agent_vision" and outcome.status == "failed" and names[attempt - 1] == "agent_dom":
            outcome.message = f"Confirmed by a second look with screenshots: {outcome.message}"
        if outcome.status == "passed" or outcome.failure_type != "test_issue":
            if attempt and outcome.status == "passed" and names[0] in ("replay", "keyword"):
                outcome.message = f"{names[0]} broke; escalated to {name}: {outcome.message}"
            break
        if attempt + 1 < len(names):  # escalate; remember why
            outcome.message = f"{name}: {outcome.message}"
    mode = "heal" if names.index(used) > 0 and names[0] in ("replay", "keyword") else MODE_OF[used]
    return outcome, used, mode


def execute_run(run_id: int, deps: RunnerDeps | None = None, *, headless: bool = True,
                heal: bool = True, case_ids: list[int] | None = None,
                base_url: str | None = None) -> None:
    """`base_url` overrides the project URL (e.g. post-release smoke on production)."""
    with session_scope() as s:
        run = s.get(Run, run_id)
        browser, viewport = run.browser, run.viewport
    deps = deps or RunnerDeps(page_factory=lambda: default_page_factory(headless, browser, viewport))
    with session_scope() as s:
        run = s.get(Run, run_id)
        run.status, run.started_at = "running", utcnow()
        project = s.get(Project, run.project_id)
        target_url = base_url or project.base_url
        cases = [c for c in project.cases if c.enabled and (not case_ids or c.id in case_ids)]
        s.commit()
        page, clients = None, {}
        try:
            page = deps.page_factory()
            for case in cases:
                for row_no, row in enumerate(case.data_sets or [{}]):
                    label = json.dumps(row, ensure_ascii=False) if row else ""
                    started = dt.datetime.now()
                    for attempt in (0, 1):
                        try:
                            outcome, used, mode = _run_row(page, case, project, run, deps, heal, target_url,
                                                           row, clients, row_no)
                        except Exception as exc:  # one broken case must not stop the run
                            if attempt == 0 and _browser_died(exc):  # Chrome crashed: restart it, retry once
                                try:
                                    page.close()
                                except Exception:
                                    pass
                                page = deps.page_factory()
                                continue
                            outcome = Outcome("error", _first_line(exc), failure_type="test_issue")
                            used, mode = "", "explore"
                        break
                    if outcome.status == "passed" and outcome.recording and used in SAVES_RECORDING:
                        case.recording = outcome.recording
                    report = build_defect(_case_dict(case), outcome, target_url)
                    if report and label:
                        report["title"] = f"{report['title']} [data: {label}]"[:300]
                        report["dataset"] = label
                    s.add(Result(
                        run_id=run.id, case_id=case.id, status=outcome.status, mode=mode, approach=used,
                        dataset=label[:300], duration=(dt.datetime.now() - started).total_seconds(),
                        message=outcome.message, failure_type=outcome.failure_type, defect=report,
                        steps=[log.to_dict() for log in outcome.logs],
                    ))
                    sync_test_defect(s, project.id, case.id, outcome.status, report, variant=label)
                    s.commit()  # dashboard shows progress live
            run.status = "done"
        except Exception as exc:
            run.status, run.error = "error", f"{type(exc).__name__}: {exc}"
        finally:
            if page:
                try:
                    page.close()
                except Exception:
                    pass
            run.finished_at = utcnow()
