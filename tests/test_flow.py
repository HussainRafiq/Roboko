"""End-to-end: generate -> explore (records) -> replay without LLM -> heal -> analytics -> API."""

from conftest import LOGIN_SCRIPT, FakePage, ScriptedLLM
from testpilot import services
from testpilot.db import Case, Result, session_scope
from testpilot.reports import project_analytics, render_run_html
from testpilot.runner import RunnerDeps, create_run, execute_run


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
    assert "Replay broke" in r.message
    # Re-recorded script now works on the changed UI without AI
    assert _result(_run(pid, ScriptedLLM([]), FakePage(button_label="Log in"))).mode == "replay"


def test_failed_verdict_is_reported_and_not_recorded():
    pid = _setup()
    llm = ScriptedLLM([{"action": "done", "verdict": "fail", "message": "no login form"}])
    assert _result(_run(pid, llm, FakePage())).status == "failed"
    with session_scope() as s:
        assert s.query(Case).one().recording is None


def test_analytics_and_report():
    pid = _setup()
    rid = _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    _run(pid, ScriptedLLM([{"action": "done", "verdict": "fail", "message": "x"}]), FakePage(), "explore")
    with session_scope() as s:
        a = project_analytics(s, pid)
        assert a["total_runs"] == 2 and a["pass_rate"] == 50.0
        assert a["flaky_cases"] == ["Login"] and a["recorded_cases"] == 1
        assert "Login" in render_run_html(s, rid)


def test_api_smoke():
    from fastapi.testclient import TestClient

    from testpilot.api import create_app

    c = TestClient(create_app())
    pid = c.post("/api/projects", json={"name": "api", "credentials": {"password": "p"}}).json()["id"]
    assert c.get(f"/api/projects/{pid}").json()["credentials"] == {"password": "***"}
    up = c.post(f"/api/projects/{pid}/documents", files={"file": ("uc.txt", b"User logs in")})
    assert up.status_code == 201
    assert c.post(f"/api/projects/{pid}/documents", files={"file": ("x.exe", b"")}).status_code == 400
    assert c.get("/api/projects/999").status_code == 404
    assert c.get("/").status_code == 200
