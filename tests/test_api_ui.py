"""Endpoints the management UI relies on."""

from fastapi.testclient import TestClient

from roboko.api import create_app
from roboko.db import Case, session_scope


def _client():
    return TestClient(create_app())


def test_documents_text_delete_and_gherkin_export():
    c = _client()
    pid = c.post("/api/projects", json={"name": "ui", "base_url": "http://x"}).json()["id"]
    doc = c.post(f"/api/projects/{pid}/documents/text", json={"name": "r.md", "text": "Users can sign in"}).json()
    assert doc["chars"] > 0 and len(c.get(f"/api/projects/{pid}/documents").json()) == 1
    assert c.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert c.get(f"/api/projects/{pid}/documents").json() == []
    c.post(f"/api/projects/{pid}/cases", json={"title": "Login", "steps": ["open"], "expected": "ok"})
    feature = c.get(f"/api/projects/{pid}/gherkin").text
    assert "Scenario: Login" in feature
    assert c.get("/api/approaches").json().keys() >= {"replay", "keyword", "agent_dom", "agent_vision", "api"}


def test_saving_an_unchanged_case_keeps_its_recording_but_changed_steps_drop_it():
    c = _client()
    pid = c.post("/api/projects", json={"name": "rec"}).json()["id"]
    cid = c.post(f"/api/projects/{pid}/cases", json={"title": "T", "steps": ["a"], "expected": "e"}).json()["id"]
    with session_scope() as s:
        s.get(Case, cid).recording = {"version": 1, "steps": []}
    same = {"title": "T2", "steps": ["a"], "expected": "e", "preconditions": [], "keywords": ""}
    assert c.put(f"/api/cases/{cid}", json=same).json()["recorded"] is True
    assert c.put(f"/api/cases/{cid}", json={**same, "steps": ["a", "b"]}).json()["recorded"] is False


def test_dashboard_page_is_served():
    html = _client().get("/").text
    assert "Roboko" in html
    assert "tabSignoff" in html and "tabDefects" in html
