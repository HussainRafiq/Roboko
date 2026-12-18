"""The tester's judgement: design, independent review, safety gate, dates and memory."""

import datetime as dt

from conftest import LOGIN_SCRIPT, FakePage, ScriptedLLM
from roboko import brain, services
from roboko.db import Case, Defect, Result, session_scope
from roboko.runner import RunnerDeps, create_run, execute_run


def _project(**plan):
    with session_scope() as s:
        p = services.create_project(s, "br", "http://app", credentials={"username": "alice", "password": "secret"})
        s.add(Case(project_id=p.id, title="Login", steps=["log in"], expected="Welcome"))
        p.plan = plan
        s.flush()
        return p.id


def _run(pid, llm):
    rid = create_run(pid, "auto")
    execute_run(rid, RunnerDeps(page_factory=FakePage, client_factory=lambda _c: llm, use_brain=True))
    with session_scope() as s:
        return s.query(Result).filter_by(run_id=rid).one()


def design(changes=False):
    return {"checks": ["A welcome message is shown"], "changes_data": changes, "reason": "r"}


def test_pass_needs_the_reviewer_to_agree_and_is_remembered():
    pid = _project()
    r = _run(pid, ScriptedLLM([design(), *LOGIN_SCRIPT, {"verdict": "pass", "evidence": "welcome shown"}]))
    assert r.status == "passed" and "Reviewer agrees" in r.message
    with session_scope() as s:
        p = services.get_project(s, pid)
        assert "Login" in p.plan["memory"] and p.plan["designs"]


def test_disagreement_is_inconclusive_not_pass_and_not_a_defect():
    pid = _project()
    r = _run(pid, ScriptedLLM([design(), *LOGIN_SCRIPT, {"verdict": "unclear", "evidence": "popup"}]))
    assert (r.status, r.failure_type, r.defect) == ("inconclusive", "needs_review", None)
    with session_scope() as s:
        assert s.query(Case).one().recording is None  # an unverified run is never recorded


def test_data_changing_case_is_skipped_unless_allowed_and_unknown_counts_as_changing():
    pid = _project()
    assert _run(pid, ScriptedLLM([design(changes=True)])).status == "skipped"
    with session_scope() as s:
        s.query(Case).one().steps = ["something new"]
    assert _run(pid, ScriptedLLM(["not json"])).status == "skipped"
    with session_scope() as s:
        p = services.get_project(s, pid)
        p.plan = {**p.plan, "allow_data_changes": True}
        s.query(Case).one().steps = ["log in again"]
    r = _run(pid, ScriptedLLM([design(changes=True), *LOGIN_SCRIPT, {"verdict": "pass", "evidence": "ok"}]))
    assert r.status == "passed"


def test_current_dates_become_placeholders():
    values = brain.builtin_values(dt.datetime(2026, 12, 2))
    assert (values["month_year"], values["today_day"]) == ("December 2026", "2")
    rec = brain.templatize({"steps": [{"action": "assert_text", "text": "December 2026"},
                                      {"action": "type", "text": "December 2026"}]}, values)
    assert [s["text"] for s in rec["steps"]] == ["{{month_year}}", "December 2026"]


def test_week_ranges_and_common_dates_become_placeholders():
    """A week heading and ordinary English dates must not be saved as text that expires."""
    from roboko.executor import execute, substitute

    clock = dt.datetime(2026, 12, 2)  # Wednesday; that week is Mon 30 Nov – Sun 6 Dec
    values = brain.builtin_values(clock)
    recorded = brain.templatize(
        {"steps": [
            {"action": "assert_text", "text": "30 Nov – 6 Dec 2026"},
            {"action": "assert_text", "text": "30 Nov - 6 Dec 2026"},
            {"action": "assert_text", "text": "30 Nov — 6 Dec 2026"},
            {"action": "assert_text", "text": "Showing 2 Dec 2026 (2 December 2026)"},
            {"action": "assert_text", "text": "December 2, 2026, then 3 Dec 2026"},
            {"action": "assert_text", "text": "3 December 2026 or December 3, 2026"},
            {"action": "assert_text", "text": "23 Nov – 29 Nov 2026"},  # the previous week
            {"action": "assert_text", "text": "12 Dec 2026 and 22 Dec 2026"},
            {"action": "assert_text", "text": "12 December 2026 and 13 Dec 2026"},
            {"action": "assert_text", "text": "Q4 December 2026"},
            {"action": "type", "text": "30 Nov – 6 Dec 2026"},
        ]},
        values,
    )
    assert [step["text"] for step in recorded["steps"]] == [
        "{{week_range}}",
        "{{week_range_hyphen}}",
        "{{week_range_em}}",
        "Showing {{today_medium}} ({{today_long}})",
        "{{today_us}}, then {{tomorrow_medium}}",
        "{{tomorrow_long}} or {{tomorrow_us}}",
        "23 Nov – 29 Nov 2026",
        "12 Dec 2026 and 22 Dec 2026",
        "12 December 2026 and 13 Dec 2026",
        "Q4 {{month_year}}",
        "30 Nov – 6 Dec 2026",
    ]
    # Sunday's medium date is a suffix of the week heading. The week must win for every dash.
    sunday = brain.builtin_values(dt.datetime(2026, 12, 6))
    sunday_rec = brain.templatize(
        {"steps": [
            {"action": "assert_text", "text": "Week of 30 Nov – 6 Dec 2026"},
            {"action": "assert_text", "text": "Week of 30 Nov - 6 Dec 2026"},
            {"action": "assert_text", "text": "Week of 30 Nov — 6 Dec 2026"},
        ]},
        sunday,
    )
    assert [s["text"] for s in sunday_rec["steps"]] == [
        "Week of {{week_range}}",
        "Week of {{week_range_hyphen}}",
        "Week of {{week_range_em}}",
    ]
    # Replay must match the same dash style on a page in the same week and the next week.
    later = brain.builtin_values(dt.datetime(2026, 12, 9))
    assert later["week_range"] == "7 Dec – 13 Dec 2026"
    assert substitute("{{week_range}} due {{today_medium}}", later) == "7 Dec – 13 Dec 2026 due 9 Dec 2026"
    for step, same_week_text, next_week_text in (
        (recorded["steps"][0], "30 Nov – 6 Dec 2026", "7 Dec – 13 Dec 2026"),
        (recorded["steps"][1], "30 Nov - 6 Dec 2026", "7 Dec - 13 Dec 2026"),
        (recorded["steps"][2], "30 Nov — 6 Dec 2026", "7 Dec — 13 Dec 2026"),
    ):
        for page_text, run_values in ((same_week_text, values), (next_week_text, later)):
            page = FakePage()
            page.visible_text = lambda text=page_text: text
            execute(page, step, base_url="http://app", credentials=run_values)
    # Single-digit week start must not rewrite a two-digit day prefix.
    same_month = brain.templatize(
        {"steps": [{"action": "assert_text", "text": "17 Dec – 13 Dec 2026"}]},
        later,
    )
    assert same_month["steps"][0]["text"] == "17 Dec – 13 Dec 2026"
    year_end = brain.builtin_values(dt.datetime(2026, 12, 31))
    assert year_end["week_range"] == "28 Dec 2026 – 3 Jan 2027"
    assert year_end["week_range_hyphen"] == "28 Dec 2026 - 3 Jan 2027"
    assert year_end["week_range_em"] == "28 Dec 2026 — 3 Jan 2027"


class ViewPage(FakePage):
    """A segmented control: clicking a view name selects it."""

    selected = "Month"

    def _elements(self):
        base = {"type": "", "text": "", "name": "", "id": "", "placeholder": "", "aria": "", "testid": "",
                "href": "", "disabled": False}
        return [{**base, "i": i, "tag": "div", "role": "radio", "label": v}
                for i, v in enumerate(["Month", "Week"])]

    def click(self, target):
        self.selected = ["Month", "Week"][self._resolve(target)]

    def visible_text(self):
        return f"showing {self.selected}"


def test_data_driven_click_is_recorded_as_placeholder_so_each_row_clicks_its_own():
    with session_scope() as s:
        p = services.create_project(s, "views", "http://app")
        s.add(Case(project_id=p.id, title="Views", data_sets=[{"view": "Month"}, {"view": "Week"}]))
        pid = p.id
    llm = ScriptedLLM([{"action": "click", "index": 0}, {"action": "assert_text", "text": "showing {{view}}"},
                       {"action": "done", "verdict": "pass", "message": "ok"}])
    rid = create_run(pid)
    execute_run(rid, RunnerDeps(page_factory=ViewPage, client_factory=lambda _c: llm))
    with session_scope() as s:
        assert [(r.status, r.approach) for r in s.query(Result).order_by(Result.id)] == [
            ("passed", "agent_dom"), ("passed", "replay")]


def test_another_rows_recording_failing_is_retested_not_reported_as_a_bug():
    with session_scope() as s:
        p = services.create_project(s, "rows", "http://app")
        s.add(Case(project_id=p.id, title="Views", data_sets=[{"view": "Month"}, {"view": "Week"}]))
        pid = p.id
    click = {"action": "click", "index": 0}
    done = {"action": "done", "verdict": "pass", "message": "ok"}
    llm = ScriptedLLM([click, {"action": "assert_text", "text": "showing Month"}, done,  # row 1 records
                       {"action": "assert_text", "text": "showing"}, done])  # row 2 explores again
    rid = create_run(pid)
    execute_run(rid, RunnerDeps(page_factory=ViewPage, client_factory=lambda _c: llm))
    with session_scope() as s:
        assert [r.status for r in s.query(Result).order_by(Result.id)] == ["passed", "passed"]
        assert s.query(Defect).count() == 0


def test_recording_that_ignores_the_row_value_can_never_pass_another_row():
    with session_scope() as s:
        p = services.create_project(s, "fp", "http://app")
        s.add(Case(project_id=p.id, title="Views", data_sets=[{"view": "Month"}, {"view": "Week"}]))
        pid = p.id
    done = {"action": "done", "verdict": "pass", "message": "ok"}
    generic = {"action": "assert_text", "text": "showing"}  # true on every view, and no click
    llm = ScriptedLLM([generic, done, generic, done])
    rid = create_run(pid)
    execute_run(rid, RunnerDeps(page_factory=ViewPage, client_factory=lambda _c: llm))
    with session_scope() as s:
        assert [r.approach for r in s.query(Result).order_by(Result.id)] == ["agent_dom", "agent_dom"]


def test_reviewer_gets_real_values_and_the_checks_that_passed():
    pid = _project()
    with session_scope() as s:
        s.query(Case).one().test_data = {"greeting": "Welcome"}
    llm = ScriptedLLM([{"checks": ["'{{greeting}}' is shown"], "changes_data": False, "reason": "r"},
                       *LOGIN_SCRIPT, {"verdict": "pass", "evidence": "ok"}])
    assert _run(pid, llm).status == "passed"
    review = next(p for p in llm.prompts if "Exact-text checks" in p)
    assert "'Welcome' is shown" in review and "{{greeting}}" not in review
    assert "machine verified" in review and 'assert_text "Welcome"' in review


def test_each_data_row_keeps_its_own_recording_and_replays_without_ai():
    with session_scope() as s:
        p = services.create_project(s, "per-row", "http://app")
        s.add(Case(project_id=p.id, title="Views", data_sets=[{"view": "Month"}, {"view": "Week"}]))
        pid = p.id
    done = {"action": "done", "verdict": "pass", "message": "ok"}

    def script(index, name):  # each row asserts something only true for itself
        return [{"action": "click", "index": index}, {"action": "assert_text", "text": f"showing {name}"}, done]

    def run(llm):
        rid = create_run(pid)
        execute_run(rid, RunnerDeps(page_factory=ViewPage, client_factory=lambda _c: llm))
        with session_scope() as s:
            return [(r.status, r.approach) for r in s.query(Result).filter_by(run_id=rid).order_by(Result.id)]

    assert [a for _, a in run(ScriptedLLM(script(0, "Month") + script(1, "Week")))] == ["agent_dom"] * 2
    assert run(ScriptedLLM([])) == [("passed", "replay")] * 2  # empty script proves no AI call


def test_clean_replay_calls_no_model_even_with_the_brain_on():
    pid = _project()
    first = ScriptedLLM([design(), *LOGIN_SCRIPT, {"verdict": "pass", "evidence": "ok"}])
    assert _run(pid, first).status == "passed"
    silent = ScriptedLLM([])
    r = _run(pid, silent)
    assert (r.status, r.approach) == ("passed", "replay") and silent.prompts == []


def test_repeated_waits_are_merged():
    from roboko.recordings import compact, store

    steps = [{"action": "wait"}, {"action": "wait"}, {"action": "click"}, {"action": "wait"}]
    assert [s["action"] for s in compact(steps)] == ["wait", "click", "wait"]
    assert len(store(None, {}, {"version": 1, "steps": steps})["steps"]) == 3
