"""Orchestrates a test run. Depends on abstractions (Page, LLMClient) injected as factories."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass

from . import config
from .agent import Outcome, explore
from .browser import Page
from .db import Case, Project, Result, Run, session_scope, utcnow
from .defects import build_defect, sync_test_defect
from .llm import LLMClient, LLMError, LLMRouter, build_router, resolve
from .recording import StepRecorder
from .replay import replay

MODES = ("auto", "explore", "replay")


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
            "priority": c.priority, "requirement_ref": c.requirement_ref}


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


def _run_case(page: Page, case: Case, project: Project, run: Run, deps: RunnerDeps, heal: bool,
              target_url: str):
    """Returns (Outcome, mode_used)."""
    base, creds = target_url, project.credentials or {}
    shot_dir = config.data_dir() / "runs" / str(run.id) / f"case_{case.id}"
    rel = f"runs/{run.id}/case_{case.id}"
    client: LLMClient | LLMRouter | None = None

    def get_client() -> LLMClient | LLMRouter:
        nonlocal client
        client = client or deps.client_factory(project.llm or {})
        return client

    def do_explore() -> Outcome:
        page.reset()
        try:
            return explore(page, resolve(get_client(), "agent"), _case_dict(case), base_url=base, credentials=creds,
                           recorder=StepRecorder(shot_dir, rel))
        except LLMError as exc:  # misconfigured provider/model/key
            return Outcome("error", f"LLM error: {exc}", failure_type="test_issue")

    wants_replay = run.mode == "replay" or (run.mode == "auto" and case.recording)
    if not wants_replay:
        return do_explore(), "explore"
    if not case.recording:
        return Outcome("skipped", "No recording yet; run in explore/auto mode first."), "replay"

    page.reset()
    outcome = replay(page, case.recording, base_url=base, credentials=creds,
                     recorder=StepRecorder(shot_dir, rel))
    # Only heal automation breakage. A failed assertion is a real product bug: never "heal" it away.
    if outcome.status == "failed" and outcome.failure_type == "test_issue" and heal and run.mode == "auto":
        healed = do_explore()  # UI changed? let the AI re-learn the flow
        healed.message = f"Replay broke ({outcome.message}); AI re-explored: {healed.message}"
        return healed, "heal"
    return outcome, "replay"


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
        page = None
        try:
            page = deps.page_factory()
            for case in cases:
                started = dt.datetime.now()
                try:
                    outcome, mode = _run_case(page, case, project, run, deps, heal, target_url)
                except Exception as exc:  # one broken case must not stop the run
                    outcome = Outcome("error", f"{type(exc).__name__}: {exc}", failure_type="test_issue")
                    mode = "explore"
                if outcome.status == "passed" and outcome.recording:
                    case.recording = outcome.recording
                s.add(Result(
                    run_id=run.id, case_id=case.id, status=outcome.status, mode=mode,
                    duration=(dt.datetime.now() - started).total_seconds(),
                    message=outcome.message, failure_type=outcome.failure_type,
                    defect=build_defect(_case_dict(case), outcome, target_url),
                    steps=[log.to_dict() for log in outcome.logs],
                ))
                sync_test_defect(s, project.id, case.id, outcome.status,
                                 build_defect(_case_dict(case), outcome, target_url))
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
