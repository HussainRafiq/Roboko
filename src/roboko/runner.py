"""Orchestrates a test run. Depends on abstractions (Page, LLMClient, Approach) injected or registered."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass

from . import brain, config, learning
from .agent import Outcome
from .approaches import APPROACHES, CaseContext
from .browser import Page
from .cleanup import clean_up
from .db import Case, Project, Result, Run, session_scope, utcnow
from .defects import build_defect, report_finding, sync_test_defect
from .executor import substitute
from .llm import LLMClient, LLMRouter, build_router, resolve
from .plan import merged_plan
from .recording import StepRecorder
from .recordings import recording_for, row_key, store
from .strategy import MODES, ladder
from .truncation import find_unreadable_text

# What each approach is called in results/reports (legacy `mode` column).
MODE_OF = {"replay": "replay", "keyword": "replay", "agent_dom": "explore", "agent_vision": "explore",
           "api": "api"}
SAVES_RECORDING = ("replay", "agent_dom", "agent_vision")


def _browser_died(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(k in text for k in ("invalid session id", "no such window", "disconnected",
                                   "not reachable", "target window already closed", "session deleted",
                                   "read timed out"))  # driver stopped answering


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
    use_brain: bool = False  # think first, verify after, remember (costs extra model calls)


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


def data_row_has_other_script(stored: dict | None, row: dict) -> bool:
    """True when replaying `row` would borrow a recording made for another data row."""
    return bool(row) and row_key(row) not in ((stored or {}).get("rows") or {})


def _clean_replay(outcome: Outcome, used: str, own_script: bool) -> bool:
    return (used in ("replay", "keyword") and outcome.status == "passed" and own_script
            and "self-healed" not in outcome.message)


def _run_row(page: Page, case: Case, project: Project, run: Run, deps: RunnerDeps, heal: bool,
             target_url: str, row: dict, clients: dict, row_no: int = 0,
             session=None) -> tuple[Outcome, str, str]:
    """One data row through the approach ladder, with the tester's judgement around it."""
    """Run one data row through the approach ladder. Returns (outcome, approach, mode)."""
    plan = merged_plan(project.plan)
    creds = {**(project.credentials or {}), **plan["roles"].get((case.test_data or {}).get("role", ""), {})}
    # the case's own test data fills its {{placeholders}} too (credentials win on a name clash)
    creds = {**{k: str(v) for k, v in (case.test_data or {}).items()}, **creds}
    case_info = _case_dict(case)
    case_info["guide"] = (plan.get("guide") or "").strip()
    if deps.use_brain:
        case_info["lessons"] = learning.relevant(plan.get("lessons") or [], case_info)
    names = ladder(case_info, mode=run.mode, heal=heal, has_recording=bool(case.recording),
                   vision_fallback=plan.get("approaches", {}).get("vision_fallback", True))
    if not names:
        return Outcome("skipped", "No recording yet; run in explore/auto mode first."), "replay", "replay"

    def get_client(role: str) -> LLMClient:
        clients.setdefault("router", deps.client_factory(project.llm or {}))
        return resolve(clients["router"], role)

    own_script = not data_row_has_other_script(case.recording, row)
    design = None
    if deps.use_brain and case_info.get("approach") != "api":
        cache = dict(plan.get("designs") or {})
        design = brain.design_case(get_client("generate"), case_info, cache)
        project.plan = {**(project.plan or {}), "designs": cache}
        if not plan.get("allow_data_changes") and (design is None or design["changes_data"]):
            why = design["reason"] if design else "could not tell whether it changes data"
            return (Outcome("skipped", f"Not run: it may change data in the application ({why}). Allow data "
                            "changes for this project (use a test account) to run it."), "", "skipped")
        case_info["checks"] = design["checks"] if design else []
        case_info["knowledge"] = brain.routes(plan)
    if design and design["changes_data"]:
        names = names[:1]  # never retry something that writes data: a second attempt duplicates records
    data_row = row  # as written in the case; recordings are kept per row
    row = {**brain.builtin_values(), **row}

    folder = f"case_{case.id}" + (f"_row{row_no}" if row_no else "")  # data rows keep their own evidence
    shot_dir = config.data_dir() / "runs" / str(run.id) / folder
    rel = f"runs/{run.id}/{folder}"
    outcome, used = Outcome("error", "nothing ran", failure_type="test_issue"), names[0]
    for attempt, name in enumerate(names):
        used = name
        page.reset()
        ctx = CaseContext(page=page, case=case_info, base_url=target_url, credentials=creds, data=row,
                          recording=recording_for(case.recording, data_row), get_client=get_client,
                          options={"guard": ("careful" if plan.get("allow_data_changes") else "read_only")
                                   if deps.use_brain else "off",
                                   "test_prefix": plan.get("test_prefix", "")},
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
    if design and design["checks"] and outcome.status in ("passed", "failed") and used != "replay":
        outcome = _review(get_client("vision"), page, case_info, design["checks"], outcome,
                          {**(case.test_data or {}), **row})
    elif (design and design["checks"] and used == "replay"
          and (outcome.failure_type == "product_defect"
               or (outcome.status == "passed" and not _clean_replay(outcome, used, own_script)))):
        outcome = _review(get_client("vision"), page, case_info, design["checks"], outcome,
                          {**(case.test_data or {}), **row})
    if deps.use_brain and outcome.status == "passed" and outcome.recording and used.startswith("agent"):
        outcome.recording = brain.templatize(outcome.recording, row)
        memory = brain.remember(dict((project.plan or {}).get("memory") or {}), case.title,
                                [log.description for log in outcome.logs if log.status == "passed"])
        project.plan = {**(project.plan or {}), "memory": memory}
    if (deps.use_brain and plan.get("check_truncation", True) and used and used != "api"
            and not _clean_replay(outcome, used, own_script)):
        for finding in find_unreadable_text(get_client("vision"), page):
            report_finding(session, project.id, finding)
    prefix = plan.get("test_prefix", "")
    if design and design["changes_data"] and plan.get("cleanup", True) and prefix and used.startswith("agent"):
        note = clean_up(page, get_client("agent"), case_info, base_url=target_url, credentials=creds,
                        prefix=prefix, shot_dir=shot_dir / "cleanup", rel=f"{rel}/cleanup")
        outcome.message = f"{outcome.message} | {note}"
    if deps.use_brain and used.startswith("agent"):  # learn from what the AI just did
        lessons = list((project.plan or {}).get("lessons") or [])
        if outcome.status in ("passed", "failed", "error"):
            lessons = learning.reward(lessons, case_info.get("lessons", []), outcome.status == "passed")
        new = learning.reflect(get_client("analyze"), case_info, outcome.status, outcome.message, outcome.logs)
        project.plan = {**(project.plan or {}), "lessons": learning.add(lessons, new, case=case.title)}
    mode = "heal" if names.index(used) > 0 and names[0] in ("replay", "keyword") else MODE_OF[used]
    return outcome, used, mode


def _review(client: LLMClient, page: Page, case: dict, checks: list[str], outcome: Outcome,
            values: dict) -> Outcome:
    """A verdict stands only if an independent reviewer agrees; otherwise a human should look."""
    verdict, evidence = brain.judge(client, page, case, [substitute(c, values) for c in checks],
                                    facts=[substitute(log.description, values) for log in outcome.logs
                                           if log.status == "passed" and log.description.startswith("assert")])
    agreed = (outcome.status == "passed" and verdict == "pass") or (outcome.status == "failed" and verdict == "fail")
    if agreed:
        outcome.message = f"{outcome.message} | Reviewer agrees: {evidence}"
        return outcome
    return Outcome("inconclusive", f"Needs human review: tester said {outcome.status}, reviewer said {verdict}. "
                   f"{evidence} | Tester: {outcome.message}", outcome.logs, failure_type="needs_review")


def execute_run(run_id: int, deps: RunnerDeps | None = None, *, headless: bool = True,
                heal: bool = True, case_ids: list[int] | None = None,
                base_url: str | None = None) -> None:
    """`base_url` overrides the project URL (e.g. post-release smoke on production)."""
    with session_scope() as s:
        run = s.get(Run, run_id)
        browser, viewport = run.browser, run.viewport
    deps = deps or RunnerDeps(page_factory=lambda: default_page_factory(headless, browser, viewport),
                              use_brain=True)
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
                                                           row, clients, row_no, session=s)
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
                        case.recording = store(case.recording, row, outcome.recording)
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
