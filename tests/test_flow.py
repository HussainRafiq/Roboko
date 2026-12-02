"""End-to-end: generate -> explore (records) -> replay without LLM -> heal -> analytics -> API."""

from conftest import LOGIN_SCRIPT, FakePage, ScriptedLLM
from roboko import services
from roboko.db import Case, Result, session_scope
from roboko.reports import project_analytics, render_run_html
from roboko.runner import RunnerDeps, create_run, execute_run


def _setup():
    with session_scope() as s:
        p = services.create_project(s, "demo", "http://app", credentials={"username": "alice", "password": "secret"})
        s.add(Case(project_id=p.id, title="Login", steps=["log in"], expected="Welcome"))
        s.flush()
        return p.id


def _run(pid, llm, page, mode="auto"):
    rid = create_run(pid, mode)
    execute_run(rid, RunnerDeps(page_factory=lambda: page, client_factory=lambda _cfg: llm))
    return rid


def _result(rid):
    with session_scope() as s:
        return s.query(Result).filter_by(run_id=rid).one()


def test_explore_records_then_replay_needs_no_llm():
    pid = _setup()
    llm = ScriptedLLM(LOGIN_SCRIPT)
    r1 = _result(_run(pid, llm, FakePage()))
    assert (r1.status, r1.mode) == ("passed", "explore")
    assert not any("secret" in p for p in llm.prompts)  # secrets never reach the LLM

    silent = ScriptedLLM([])  # any LLM call would raise
    r2 = _result(_run(pid, silent, FakePage()))
    assert (r2.status, r2.mode) == ("passed", "replay")


def test_broken_replay_heals_via_ai_and_rerecords():
    pid = _setup()
    _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    r = _result(_run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage(button_label="Log in")))
    assert (r.status, r.mode) == ("passed", "heal")
    assert "broke; escalated to agent_dom" in r.message
    # Re-recorded script now works on the changed UI without AI
    assert _result(_run(pid, ScriptedLLM([]), FakePage(button_label="Log in"))).mode == "replay"


def test_failed_verdict_is_reported_and_not_recorded():
    pid = _setup()
    fail = {"action": "done", "verdict": "fail", "message": "no login form"}
    llm = ScriptedLLM([fail, fail])  # second opinion (vision) must agree before it counts as a failure
    assert _result(_run(pid, llm, FakePage())).status == "failed"
    with session_scope() as s:
        assert s.query(Case).one().recording is None


def test_analytics_and_report():
    pid = _setup()
    rid = _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    _run(pid, ScriptedLLM([{"action": "done", "verdict": "fail", "message": "x"}] * 2), FakePage(), "explore")
    with session_scope() as s:
        a = project_analytics(s, pid)
        assert a["total_runs"] == 2 and a["pass_rate"] == 50.0
        assert a["flaky_cases"] == ["Login"] and a["recorded_cases"] == 1
        assert "Login" in render_run_html(s, rid)


def test_api_smoke():
    from fastapi.testclient import TestClient

    from roboko.api import create_app

    c = TestClient(create_app())
    pid = c.post("/api/projects", json={"name": "api", "credentials": {"password": "p"}}).json()["id"]
    assert c.get(f"/api/projects/{pid}").json()["credentials"] == {"password": "***"}
    up = c.post(f"/api/projects/{pid}/documents", files={"file": ("uc.txt", b"User logs in")})
    assert up.status_code == 201
    assert c.post(f"/api/projects/{pid}/documents", files={"file": ("x.exe", b"")}).status_code == 400
    assert c.get("/api/projects/999").status_code == 404
    assert c.get("/").status_code == 200


def test_product_bug_is_reported_as_defect_and_never_healed():
    pid = _setup()
    _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())  # records a good script
    # App regression: login no longer works. Replay's assertion fails -> real bug, no AI involved.
    r = _result(_run(pid, ScriptedLLM([]), FakePage(login_works=False)))
    assert (r.status, r.mode, r.failure_type) == ("failed", "replay", "product_defect")
    assert r.defect["severity"] == "minor" and "Welcome" in r.defect["actual"]
    assert r.defect["steps_to_reproduce"][-1].startswith("assert_text")
    with session_scope() as s:
        a = project_analytics(s, pid)
    assert a["failure_types"] == {"product_defect": 1}
    assert a["defects_by_severity"] == {"minor": 1}


def test_stale_locator_is_test_issue_not_defect():
    pid = _setup()
    _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    r = _result(_run(pid, ScriptedLLM([{"action": "done", "verdict": "fail", "message": "x"}]),
                     FakePage(button_label="Log in"), "replay"))
    assert (r.failure_type, r.defect) == ("test_issue", None)


def test_traceability_and_run_filters():
    from roboko.runner import select_case_ids

    pid = _setup()
    with session_scope() as s:
        s.add(Case(project_id=pid, title="Smoke", test_type="smoke", priority="high", requirement_ref="REQ-1"))
        s.add(Case(project_id=pid, title="Edge", test_type="boundary", priority="low", requirement_ref="REQ-2"))
    assert len(select_case_ids(pid, test_type="smoke")) == 1
    assert len(select_case_ids(pid, priority="low")) == 1
    assert select_case_ids(pid) is None
    with session_scope() as s:
        trace = {t["requirement"]: t["status"] for t in project_analytics(s, pid)["traceability"]}
    assert trace["REQ-1"] == "not run" and trace["(unmapped)"] == "not run"
