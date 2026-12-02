"""The local server must not leak its database or obey other websites."""

from fastapi.testclient import TestClient

from roboko import config
from roboko.api import create_app


def test_database_is_not_downloadable_but_run_evidence_is():
    run_dir = config.data_dir() / "runs" / "1"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "shot.png").write_bytes(b"png")
    (config.data_dir() / "roboko.db").write_bytes(b"secret")
    client = TestClient(create_app())
    assert client.get("/artifacts/runs/1/shot.png").status_code == 200
    for path in ("/artifacts/roboko.db", "/artifacts/runs/../roboko.db", "/artifacts/runs/%2e%2e/roboko.db"):
        assert client.get(path).status_code == 404, path


def test_other_origins_and_unknown_hosts_are_refused():
    client = TestClient(create_app())
    body = {"name": "x"}
    assert client.post("/api/projects", json=body, headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/projects", headers={"host": "evil.example"}).status_code == 403
    assert client.post("/api/projects", json=body, headers={"origin": "http://testserver"}).status_code == 201
