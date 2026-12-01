"""SQA process: defect lifecycle, plan, sign-off, audits (with fake inspector)."""

from conftest import LOGIN_SCRIPT, FakePage, ScriptedLLM
from roboko import services, signoff
from roboko.audits.base import AuditContext
from roboko.audits.checks import PerformanceCheck, SecurityCheck
from roboko.browser import BrowserInspector
from roboko.db import Case, Defect, Run, session_scope
from roboko.plan import generate_plan, merged_plan
from roboko.runner import RunnerDeps, create_run, execute_run


def _project(**plan):
    with session_scope() as s:
        p = services.create_project(s, "sqa", "http://app", credentials={"username": "alice", "password": "secret"})
        s.add(Case(project_id=p.id, title="Login", steps=["log in"], expected="Welcome", priority="high"))
        p.plan = plan
        s.flush()
        return p.id


def _run(pid, llm, page, mode="auto"):
    rid = create_run(pid, mode)
    execute_run(rid, RunnerDeps(page_factory=lambda: page, client_factory=lambda _c: llm))
    return rid


def _defects(pid):
    with session_scope() as s:
        return [(d.status, d.reopen_count) for d in s.query(Defect).filter_by(project_id=pid).order_by(Defect.id)]


def test_defect_lifecycle_open_autoclose_reopen_without_duplicates():
    pid = _project()
    _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    assert _defects(pid) == []
    _run(pid, ScriptedLLM([]), FakePage(login_works=False))  # regression -> defect opens
    assert _defects(pid) == [("open", 0)]
    _run(pid, ScriptedLLM([]), FakePage(login_works=False))  # still failing -> no duplicate
    assert _defects(pid) == [("open", 0)]
    _run(pid, ScriptedLLM([]), FakePage())  # fixed: the replay is the automatic retest
    assert _defects(pid) == [("closed", 0)]
    _run(pid, ScriptedLLM([]), FakePage(login_works=False))  # broke again
    assert _defects(pid) == [("reopened", 1)]


def test_signoff_go_no_go():
    pid = _project(exit_criteria={"required_audits": []})
    with session_scope() as s:
        assert signoff.evaluate(s, pid, check_url=False)["decision"] == "NO-GO"  # nothing executed
    _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    with session_scope() as s:
        assert signoff.evaluate(s, pid, check_url=False)["decision"] == "GO"
    _run(pid, ScriptedLLM([]), FakePage(login_works=False))
    with session_scope() as s:
        v = signoff.evaluate(s, pid, check_url=False)
        names = {c["name"] for c in v["criteria"] if not c["ok"]}
        assert v["decision"] == "NO-GO" and "Open major defects" in names  # high priority -> major


def test_signoff_requires_uat_and_browser_coverage():
    pid = _project(exit_criteria={"required_audits": [], "require_uat": True}, browsers=["chrome", "firefox"])
    _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    with session_scope() as s:
        failed = {c["name"] for c in signoff.evaluate(s, pid, check_url=False)["criteria"] if not c["ok"]}
        assert failed == {"UAT approval", "Browser coverage"}
        row = signoff.record(s, pid, uat_approved_by="Dana (client)", check_url=False)
        assert row.decision == "NO-GO"  # firefox still not run
        assert signoff._last_uat(s, pid) == "Dana (client)"


def test_plan_defaults_and_user_values_win():
    plan = merged_plan({"exit_criteria": {"min_pass_rate": 99}})
    assert plan["exit_criteria"]["min_pass_rate"] == 99 and plan["exit_criteria"]["max_open_critical"] == 0
    llm = ScriptedLLM([{"in_scope": ["login"], "pages": ["/login"], "risks": ["auth"], "notes": "n"}])
    out = generate_plan(llm, "app", "http://app", ["doc"], {"pages": ["/mine"]})
    assert out["pages"] == ["/mine"] and out["in_scope"] == ["login"]


class FakeInspector(BrowserInspector):
    def __init__(self, timing=None, cookies=()):
        self.timing, self._cookies = timing, list(cookies)

    def evaluate(self, script, *args):
        return self.timing if "navigation" in script else []

    def set_viewport(self, w, h): ...
    def cookies(self):
        return self._cookies

    def console_errors(self):
        return []

    def run_axe(self):
        return []


def test_performance_and_security_checks():
    slow = FakeInspector({"ttfb": 2000, "load": 9000, "dcl": 1, "bytes": 100, "slow": []})
    ctx = AuditContext(page=None, inspector=slow, url="http://x.test/", viewport="desktop")
    rules = {f.rule for f in PerformanceCheck().run(ctx)}
    assert rules == {"slow-load", "slow-ttfb"}

    sec = FakeInspector(cookies=[{"name": "sessionid", "secure": False, "httpOnly": False}])
    ctx = AuditContext(page=None, inspector=sec, url="https://127.0.0.1:1/", viewport="desktop")
    rules = {f.rule for f in SecurityCheck().run(ctx)}
    assert {"cookie-not-secure", "cookie-not-httponly"} <= rules


def test_run_records_browser_and_viewport():
    pid = _project()
    rid = create_run(pid, "auto", browser="firefox", viewport="390x844")
    with session_scope() as s:
        run = s.get(Run, rid)
        assert (run.browser, run.viewport) == ("firefox", "390x844")
