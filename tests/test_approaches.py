"""Every testing approach, and the ladder that chooses between them."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import LOGIN_SCRIPT, FakePage, ScriptedLLM
from roboko import services
from roboko.bdd import from_gherkin, to_gherkin
from roboko.db import Case, Defect, Result, session_scope
from roboko.keywords import KeywordError, parse_keywords, parse_line
from roboko.model import crawl, discover, generate_model_cases
from roboko.runner import RunnerDeps, create_run, execute_run
from roboko.strategy import explain, ladder, normalize_generated


def _project(**case):
    with session_scope() as s:
        p = services.create_project(s, "ap", "http://app", credentials={"username": "alice", "password": "secret"})
        s.add(Case(project_id=p.id, title="Login", steps=["log in"], expected="Welcome", **case))
        s.flush()
        return p.id


def _run(pid, llm, page, mode="auto"):
    rid = create_run(pid, mode)
    execute_run(rid, RunnerDeps(page_factory=lambda: page, client_factory=lambda _c: llm))
    return rid


def _results(rid):
    with session_scope() as s:
        return s.query(Result).filter_by(run_id=rid).order_by(Result.id).all()


# ---- ladder
def test_ladder_orders_cheap_to_smart():
    assert ladder({}, has_recording=True) == ["replay", "agent_dom", "agent_vision"]
    assert ladder({}, has_recording=False) == ["agent_dom", "agent_vision"]
    assert ladder({}, has_recording=True, heal=False) == ["replay"]
    assert ladder({"keywords": "Open"}) == ["keyword", "agent_dom", "agent_vision"]
    assert ladder({"approach": "api"}) == ["api"]
    assert ladder({}, mode="replay", has_recording=False) == []
    assert ladder({}, mode="explore", has_recording=True, vision_fallback=False) == ["agent_dom"]


def test_normalize_generated_distrusts_broken_api_choice():
    assert normalize_generated({"approach": "api"})["approach"] == "ui"
    ok = normalize_generated({"approach": "api", "api_spec": {"requests": [{"url": "/x"}]},
                              "data_sets": [{"a": 1}]})
    assert ok["approach"] == "api" and ok["data_sets"] == [{"a": "1"}]
    assert "data-driven x1" in explain({"data_sets": [{"a": "1"}], "approach_reason": "why"})


# ---- vision escalation + coordinate click
def test_vision_fallback_when_dom_agent_cannot_proceed():
    pid = _project()
    bad = {"action": "click", "index": 99}
    llm = ScriptedLLM([bad, bad, bad,  # DOM agent: nothing matches -> test issue -> escalate
                       LOGIN_SCRIPT[0], LOGIN_SCRIPT[1], {"action": "click_xy", "x": 5, "y": 5},
                       LOGIN_SCRIPT[3], LOGIN_SCRIPT[4]])
    (r,) = _results(_run(pid, llm, FakePage()))
    assert (r.status, r.approach) == ("passed", "agent_vision")
    assert llm.images_seen >= 1  # the screenshot reached the model
    with session_scope() as s:
        steps = s.query(Case).one().recording["steps"]
    assert any(st["action"] == "click_xy" and st["fragile"] for st in steps)


# ---- local self-heal (no AI)
def test_replay_heals_renamed_label_locally_without_ai():
    pid = _project()
    _run(pid, ScriptedLLM(LOGIN_SCRIPT), FakePage())
    (r,) = _results(_run(pid, ScriptedLLM([]), FakePage(button_label="Sign In")))
    assert (r.status, r.approach, r.mode) == ("passed", "replay", "replay")
    assert "self-healed 1" in r.message
    with session_scope() as s:
        names = [loc.get("name") for st in s.query(Case).one().recording["steps"] if st["action"] == "click"
                 for loc in st["locators"] if loc["by"] == "role"]
    assert names == ["Sign In"]  # recording refreshed


# ---- keyword-driven + BDD
def test_keyword_parsing():
    assert parse_line('Click button "Sign in"')["locators"][0] == {"by": "role", "role": "button", "name": "Sign in"}
    assert parse_line('When I type "{{p}}" into the field "Password"')["text"] == "{{p}}"
    assert parse_line('Then I see "Welcome"') == {"action": "assert_text", "text": "Welcome"}
    assert parse_line("Make coffee") is None
    with pytest.raises(KeywordError):
        parse_keywords('Open "/"\nMake coffee')


FEATURE = """Feature: Login
  Scenario Outline: Login as <user>
    Given I open "/login"
    When I type "<user>" into textbox "username"
    And I type "<pw>" into textbox "password"
    And I click button "Sign in"
    Then I see "Welcome"
    Examples:
      | user  | pw     |
      | alice | secret |
      | alice | wrong  |

  Scenario: Prose scenario
    When the user reads the terms
    Then they are happy
"""


def test_gherkin_import_runs_data_driven_with_no_ai_and_tracks_defect_per_row():
    cases = from_gherkin(FEATURE)
    assert cases[0]["keywords"] and len(cases[0]["data_sets"]) == 2 and cases[1]["keywords"] == ""
    assert "Scenario Outline" in to_gherkin(cases[0])
    with session_scope() as s:
        p = services.create_project(s, "bdd", "http://app")
        made = services.import_gherkin(s, p.id, FEATURE)
        assert [c.approach for c in made] == ["keyword", "ui"]
        s.query(Case).filter_by(title="Prose scenario").delete()
        pid = p.id
    rows = _results(_run(pid, ScriptedLLM([]), FakePage()))  # empty script proves no AI call
    assert [(r.status, r.approach) for r in rows] == [("passed", "keyword"), ("failed", "keyword")]
    assert "alice" in rows[0].dataset
    assert rows[1].failure_type == "product_defect"
    with session_scope() as s:
        d = s.query(Defect).one()
        assert "wrong" in d.title and d.status == "open"


def test_data_driven_ai_explores_once_then_replays_other_rows():
    pid = _project(data_sets=[{"u": "alice", "p": "secret"}, {"u": "alice", "p": "secret"}])
    script = [{"action": "type", "index": 0, "text": "{{u}}"}, {"action": "type", "index": 1, "text": "{{p}}"},
              *LOGIN_SCRIPT[2:]]
    rows = _results(_run(pid, ScriptedLLM(script), FakePage()))
    assert [(r.status, r.approach) for r in rows] == [("passed", "agent_dom"), ("passed", "replay")]


# ---- API-level
class Api(BaseHTTPRequestHandler):
    def _send(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))  # drain, or Windows resets the socket
        self._send(200, {"token": "t0k"})

    def do_GET(self):
        ok = self.headers.get("Authorization") == "Bearer t0k"
        self._send(200 if ok else 401, {"user": {"name": "alice"}})

    def log_message(self, *a):
        pass


def test_api_approach_chains_requests_and_flags_product_defects():
    srv = HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    spec = {"requests": [
        {"method": "POST", "url": "/login", "json": {"user": "{{username}}"}, "save": {"token": "token"}},
        {"method": "GET", "url": "/me", "headers": {"Authorization": "Bearer {{token}}"},
         "expect_json": {"user.name": "alice"}}]}
    try:
        with session_scope() as s:
            p = services.create_project(s, "api", base, credentials={"username": "alice"})
            s.add(Case(project_id=p.id, title="Me", approach="api", api_spec=spec, priority="high"))
            pid = p.id
        (r,) = _results(_run(pid, ScriptedLLM([]), FakePage()))
        assert (r.status, r.approach, r.mode) == ("passed", "api", "api"), r.message
        broken = json.loads(json.dumps(spec))
        broken["requests"][1]["expect_json"] = {"user.name": "bob"}
        with session_scope() as s:
            s.query(Case).one().api_spec = broken
        (r2,) = _results(_run(pid, ScriptedLLM([]), FakePage()))
        assert (r2.status, r2.failure_type) == ("failed", "product_defect") and "bob" in r2.message
    finally:
        srv.shutdown()


# ---- model-based
class LinkSite(FakePage):
    PAGES = {"http://app/": ("Home", ["/about", "/login"]), "http://app/about": ("About", ["/"]),
             "http://app/login": ("Login", [])}

    def goto(self, url):
        self.url = url

    def snapshot(self):
        title, links = self.PAGES[self.url]
        els = [{"i": i, "tag": "a", "href": h, "text": h.strip("/") or "home", "label": h.strip("/") or "home"}
               for i, h in enumerate(links)]
        return {"url": self.url, "title": title, "text": "", "elements": els}


def test_model_based_discovery_generates_keyword_path_tests():
    model = crawl(LinkSite(), "http://app/", max_pages=5)
    assert {n["path"] for n in model["nodes"]} == {"/", "/about", "/login"}
    cases = generate_model_cases(model)
    assert any(c["title"].startswith("Page loads: /about") for c in cases)
    assert any("Click link" in c["keywords"] for c in cases)
    with session_scope() as s:
        p = services.create_project(s, "m", "http://app/")
        out = discover(s, p.id, LinkSite())
        assert out["pages"] == 3 and out["cases_created"] == len(cases)
        assert p.plan["pages"] == ["/", "/about", "/login"]


def test_one_ai_fail_verdict_is_not_a_defect_until_vision_confirms():
    pid = _project()
    fail = {"action": "done", "verdict": "fail", "message": "login page missing"}
    # DOM agent says fail (e.g. it judged a still-loading page); the vision look finds the login works.
    llm = ScriptedLLM([fail, *LOGIN_SCRIPT])
    (r,) = _results(_run(pid, llm, FakePage()))
    assert (r.status, r.approach) == ("passed", "agent_vision")
    with session_scope() as s:
        assert s.query(Defect).count() == 0


def test_confirmed_failure_is_reported_with_both_opinions():
    pid = _project()
    fail = {"action": "done", "verdict": "fail", "message": "no login form"}
    (r,) = _results(_run(pid, ScriptedLLM([fail, fail]), FakePage()))
    assert (r.status, r.failure_type, r.approach) == ("failed", "product_defect", "agent_vision")
    assert "Confirmed by a second look" in r.message


def test_agent_that_rechecks_the_same_assertion_is_closed_as_passed():
    pid = _project()
    loop = {"action": "assert_text", "text": "Welcome"}
    llm = ScriptedLLM([*LOGIN_SCRIPT[:3], loop, loop, loop, loop])  # never says done
    (r,) = _results(_run(pid, llm, FakePage()))
    assert (r.status, r.approach) == ("passed", "agent_dom")
    assert "re-checking" in r.message


class CrashOnce(FakePage):
    crashes = 1

    def goto(self, url):
        if CrashOnce.crashes:
            CrashOnce.crashes -= 1
            raise RuntimeError("invalid session id: browser crashed\nStacktrace: ...")
        super().goto(url)


def test_browser_crash_restarts_browser_and_retries_the_case_once():
    CrashOnce.crashes = 1
    pid = _project()
    pages = []
    rid = create_run(pid, "auto")
    execute_run(rid, RunnerDeps(page_factory=lambda: pages.append(CrashOnce()) or pages[-1],
                                client_factory=lambda _c: ScriptedLLM(LOGIN_SCRIPT)))
    (r,) = _results(rid)
    assert r.status == "passed" and len(pages) == 2


def test_persistent_crash_is_reported_as_a_short_test_issue():
    CrashOnce.crashes = 5
    pid = _project()
    rid = create_run(pid, "auto")
    execute_run(rid, RunnerDeps(page_factory=lambda: CrashOnce(), client_factory=lambda _c: ScriptedLLM([])))
    (r,) = _results(rid)
    assert (r.status, r.failure_type) == ("error", "test_issue") and "\n" not in r.message
