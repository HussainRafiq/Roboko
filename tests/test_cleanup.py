"""Verified creates are not "errors", cleanup runs, and only test records may be deleted."""

from conftest import FakePage, ScriptedLLM
from roboko import services
from roboko.agent import _proof_end, explore
from roboko.db import Case, Result, session_scope
from roboko.recording import StepRecorder
from roboko.runner import RunnerDeps, create_run, execute_run

CREATE = {"action": "click", "hint": {"name": "Create event"}}


def test_proof_requires_a_submit_then_an_assertion_naming_the_cases_own_data():
    data = {"title": "ROBOKO TEST Sync"}
    proof = {"action": "assert_text", "text": "{{title}}"}
    assert _proof_end([CREATE, proof, {"action": "click"}], data) == 2
    assert _proof_end([proof], data) == 0  # nothing was submitted
    assert _proof_end([CREATE, {"action": "assert_text", "text": "Calendar"}], data) == 0  # generic text


class RecordPage(FakePage):
    """One Delete button next to a record title."""

    def __init__(self, title="Board meeting"):
        super().__init__()
        self.title, self.deleted = title, False

    def _elements(self):
        base = {"type": "", "text": "", "name": "", "id": "", "placeholder": "", "aria": "", "testid": "",
                "href": "", "disabled": False}
        return [{**base, "i": 0, "tag": "button", "role": "button", "label": "Delete event"}]

    def click(self, target):
        self.deleted = True

    def snapshot(self):
        return {"url": "http://app/", "title": "t", "elements": self._elements(), "text": self.title}


def _try_delete(page, tmp_path):
    llm = ScriptedLLM([{"action": "click", "index": 0}, {"action": "done", "verdict": "pass", "message": "x"}])
    explore(page, llm, {"title": "c"}, base_url="http://app", credentials={}, guard="careful",
            test_prefix="ROBOKO TEST", recorder=StepRecorder(tmp_path, "r"))
    return page.deleted


def test_only_records_with_the_test_prefix_can_be_deleted(tmp_path):
    assert _try_delete(RecordPage("Board meeting"), tmp_path) is False
    assert _try_delete(RecordPage("ROBOKO TEST Sync"), tmp_path) is True


def test_cleanup_runs_after_a_data_changing_case():
    with session_scope() as s:
        p = services.create_project(s, "cl", "http://app")
        s.add(Case(project_id=p.id, title="Create", steps=["create"], expected="made"))
        services.update_plan(s, p.id, {"allow_data_changes": True, "check_truncation": False})
        pid = p.id
    done = {"action": "done", "verdict": "pass", "message": "made"}
    llm = ScriptedLLM([{"checks": [], "changes_data": True, "reason": "creates"}, done, done])
    rid = create_run(pid, "explore")
    execute_run(rid, RunnerDeps(page_factory=FakePage, client_factory=lambda _c: llm, use_brain=True))
    with session_scope() as s:
        message = s.query(Result).filter_by(run_id=rid).one().message
    assert "Cleanup reported done" in message and any("Clean up after" in x for x in llm.prompts)
