"""Results you can trust: cut-off text with hover, soft first assertion, excluded runs."""

from conftest import LOGIN_SCRIPT, FakePage, ScriptedLLM
from roboko import services, signoff
from roboko.db import Case, Result, session_scope
from roboko.reports import project_analytics
from roboko.runner import RunnerDeps, create_run, execute_run
from roboko.truncation import find_unreadable_text


class HoverPage(FakePage):
    hovered = None

    def hover_at(self, x, y):
        self.hovered = (x, y)


FOUND = {"items": [{"text": "30 Nov - 6 Dec ...", "x": 10, "y": 20}]}


def test_cut_off_text_is_reported_only_when_hover_does_not_reveal_it():
    page = HoverPage()
    assert find_unreadable_text(ScriptedLLM([FOUND, {"revealed": True}]), page) == []
    assert page.hovered == (10, 20)
    (finding,) = find_unreadable_text(ScriptedLLM([FOUND, {"revealed": False}]), HoverPage())
    assert "30 Nov" in finding.message and finding.severity == "minor"
    assert find_unreadable_text(ScriptedLLM(["not json"]), HoverPage()) == []  # never invent a defect


def _project():
    with session_scope() as s:
        p = services.create_project(s, "t", "http://app", credentials={"username": "alice", "password": "secret"})
        s.add(Case(project_id=p.id, title="Login", steps=["log in"], expected="Welcome"))
        s.flush()
        return p.id


def _run(pid, llm):
    rid = create_run(pid, "explore")
    execute_run(rid, RunnerDeps(page_factory=FakePage, client_factory=lambda _c: llm))
    return rid


def test_one_missed_assertion_is_feedback_not_failure(monkeypatch):
    monkeypatch.setattr("roboko.executor.ASSERT_WAIT", 0.1)
    pid = _project()
    off_screen = {"action": "assert_text", "text": "1 AM"}
    rid = _run(pid, ScriptedLLM([*LOGIN_SCRIPT[:3], off_screen, *LOGIN_SCRIPT[3:]]))
    with session_scope() as s:
        assert s.query(Result).filter_by(run_id=rid).one().status == "passed"
        assert all(st.get("text") != "1 AM" for st in s.query(Case).one().recording["steps"])


def test_excluded_runs_do_not_count():
    pid = _project()
    fail = {"action": "done", "verdict": "fail", "message": "tool bug"}
    bad = _run(pid, ScriptedLLM([fail, fail]))
    _run(pid, ScriptedLLM(LOGIN_SCRIPT))
    with session_scope() as s:
        assert project_analytics(s, pid)["pass_rate"] == 50.0
        services.update_plan(s, pid, {"excluded_runs": {str(bad): "broken by the tool"}})
        a = project_analytics(s, pid)
        assert a["pass_rate"] == 100.0 and len(a["trend"]) == 1
        names = {c["name"]: c["actual"] for c in signoff.evaluate(s, pid, check_url=False)["criteria"]}
        assert names["Pass rate"] == "100.0%"


def test_read_only_testing_refuses_blind_unnamed_and_risky_clicks():
    from roboko.agent import _blocked

    button = {"tag": "button", "role": "button"}
    assert _blocked("click_xy", None)
    assert _blocked("click", {**button, "label": ""})
    for name in ("Send", "Voice call", "Delete event", "Switch to dark mode", "Clock in"):
        assert _blocked("click", {**button, "label": name}), name
    for name in ("Sign In", "Apps", "Month", "Today", "Calendar Beta"):
        assert not _blocked("click", {**button, "label": name}), name


def test_project_guide_reaches_the_ai_tester():
    pid = _project()
    with session_scope() as s:
        services.update_plan(s, pid, {"guide": "Work only in the Acme workspace."})
    llm = ScriptedLLM(LOGIN_SCRIPT)
    _run(pid, llm)
    assert all("PROJECT GUIDE" in p and "Acme workspace" in p for p in llm.prompts)


def test_allowing_data_changes_still_blocks_blind_clicks_calls_and_payments():
    from roboko.agent import _blocked

    button = {"tag": "button", "role": "button"}
    assert _blocked("click_xy", None, "careful") and _blocked("click", {**button, "label": ""}, "careful")
    for name in ("Voice call", "Pay now", "Hire AI Employee", "Log out", "Vault Shared passwords and keys"):
        assert _blocked("click", {**button, "label": name}, "careful"), name
    for name in ("Save", "Create", "Delete event", "New event"):
        assert not _blocked("click", {**button, "label": name}, "careful"), name


def test_case_test_data_fills_placeholders():
    pid = _project()
    with session_scope() as s:
        s.query(Case).one().test_data = {"who": "alice"}
    script = [{"action": "type", "index": 0, "text": "{{who}}"}, *LOGIN_SCRIPT[1:]]
    rid = _run(pid, ScriptedLLM(script))
    with session_scope() as s:
        assert s.query(Result).filter_by(run_id=rid).one().status == "passed"


def test_a_data_changing_case_is_never_attempted_twice():
    pid = _project()
    with session_scope() as s:
        services.update_plan(s, pid, {"allow_data_changes": True})
    design = {"checks": ["x"], "changes_data": True, "reason": "creates"}
    bad = {"action": "click", "index": 99}
    llm = ScriptedLLM([design, bad, bad, bad])  # a second attempt would need more replies
    rid = create_run(pid, "explore")
    execute_run(rid, RunnerDeps(page_factory=FakePage, client_factory=lambda _c: llm, use_brain=True))
    with session_scope() as s:
        r = s.query(Result).filter_by(run_id=rid).one()
        assert (r.status, r.approach) == ("error", "agent_dom")
