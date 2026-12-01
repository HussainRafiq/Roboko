"""Real Chrome + Selenium against a local site (scripted LLM). Skipped if Chrome is unavailable."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import LOGIN_SCRIPT, ScriptedLLM
from testpilot import services
from testpilot.db import Case, Result, session_scope
from testpilot.runner import RunnerDeps, create_run, execute_run

PAGE = b"""<html><body><h1>Sign in</h1>
<input name="username" placeholder="User"><input name="password" type="password">
<button onclick="if(document.getElementsByName('username')[0].value=='alice'&&
document.getElementsByName('password')[0].value=='secret'){document.body.innerHTML='<h1>Welcome back</h1>'}">Sign in</button>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *a):
        pass


@pytest.fixture
def site():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/"
    srv.shutdown()


@pytest.mark.browser
def test_real_chrome_explore_then_replay(site):
    from testpilot.runner import default_page_factory

    try:
        page = default_page_factory(headless=True)
    except Exception as exc:
        pytest.skip(f"Chrome unavailable: {exc}")
    with session_scope() as s:
        p = services.create_project(s, "live", site, credentials={"username": "alice", "password": "secret"})
        s.add(Case(project_id=p.id, title="Login", steps=["log in"], expected="Welcome"))
        s.flush()
        pid = p.id

    def go(llm):
        rid = create_run(pid)
        execute_run(rid, RunnerDeps(page_factory=lambda: page, client_factory=lambda _c: llm))
        with session_scope() as s:
            return s.query(Result).filter_by(run_id=rid).one()

    r1 = go(ScriptedLLM(LOGIN_SCRIPT))
    assert (r1.status, r1.mode) == ("passed", "explore"), r1.message
    page = default_page_factory(headless=True)  # runner closes the browser after each run
    r2 = go(ScriptedLLM([]))
    assert (r2.status, r2.mode) == ("passed", "replay"), r2.message
