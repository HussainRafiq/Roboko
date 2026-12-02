"""The tester learns: from its own runs and from a person's corrections."""

from conftest import LOGIN_SCRIPT, FakePage, ScriptedLLM
from roboko import learning, services
from roboko.db import Case, Result, session_scope
from roboko.runner import RunnerDeps, create_run, execute_run

CASE = {"title": "Open calendar", "steps": ["open the calendar menu"], "expected": "calendar shown"}


def test_lessons_are_deduplicated_scrubbed_ranked_and_forgotten_when_useless():
    items = learning.add([], ["Calendar is under the Apps menu", "calendar is under the apps menu",
                              "Sign in as bob@corp.com before the calendar"], case="Open calendar")
    assert len(items) == 2 and "bob@corp.com" not in items[1]["text"]
    items = learning.add(items, ["Person says the empty calendar is correct"], case="x", source="human")
    assert learning.relevant(items, CASE)[0].startswith("Person says")
    assert learning.relevant(items, {"title": "Pay invoice", "steps": [], "expected": ""})[0].startswith("Person")
    for _ in range(3):
        items = learning.reward(items, [x["text"] for x in items], passed=False)
    assert [x["source"] for x in items] == ["human"]  # a person's word is never pruned


def _project():
    with session_scope() as s:
        p = services.create_project(s, "learn", "http://app", credentials={"username": "alice", "password": "secret"})
        s.add(Case(project_id=p.id, title="Login", steps=["log in"], expected="Welcome"))
        s.flush()
        return p.id


def _run(pid, llm):
    rid = create_run(pid, "explore")
    execute_run(rid, RunnerDeps(page_factory=FakePage, client_factory=lambda _c: llm, use_brain=True))
    with session_scope() as s:
        return s.query(Result).filter_by(run_id=rid).one()


def test_what_one_run_learns_the_next_run_is_told():
    pid = _project()
    design = {"checks": [], "changes_data": False, "reason": "r"}
    with session_scope() as s:
        services.update_plan(s, pid, {"check_truncation": False})
    _run(pid, ScriptedLLM([design, *LOGIN_SCRIPT, {"lessons": ["The login button is called Sign in"]}]))
    second = ScriptedLLM([design, *LOGIN_SCRIPT, {"lessons": []}])
    _run(pid, second)
    assert any("LESSONS LEARNED" in p and "Sign in" in p for p in second.prompts)


def test_a_correction_fixes_the_report_and_is_remembered():
    pid = _project()
    fail = {"action": "done", "verdict": "fail", "message": "empty list"}
    with session_scope() as s:
        services.update_plan(s, pid, {"check_truncation": False})
    r = _run(pid, ScriptedLLM([{"checks": [], "changes_data": False, "reason": "r"}, fail, fail, {"lessons": []}]))
    with session_scope() as s:
        out = services.give_feedback(s, r.id, "passed", "An empty list is correct here")
        plan = services.get_plan(s, pid)["plan"]
        assert s.get(Result, r.id).status == "passed" and s.get(Result, r.id).defect is None
    assert "empty list is correct" in out["lesson"]
    assert plan["lessons"][0]["source"] == "human" and plan["designs"] == {}
