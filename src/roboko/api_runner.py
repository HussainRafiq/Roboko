"""API-level testing: skip the UI and call the backend directly (status, headers, JSON, chaining).

spec = {"requests": [{"name": str, "method": "POST", "url": "/api/login", "headers": {}, "json": {},
        "params": {}, "expect_status": 200, "expect_json": {"user.name": "alice"},
        "expect_contains": "ok", "save": {"token": "access_token"}}]}
Saved values are available to later requests as {{token}}; secrets use the project's {{placeholders}}.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin

import httpx

from .agent import Outcome
from .executor import substitute
from .recording import StepLog, StepRecorder


def jget(obj, path: str):
    """Tiny JSON path: 'data.items.0.id' (a leading '$.' is optional)."""
    for part in re.sub(r"^\$\.?", "", path).split("."):
        if part == "":
            continue
        if isinstance(obj, list):
            obj = obj[int(part)]
        elif isinstance(obj, dict):
            obj = obj[part]
        else:
            raise KeyError(path)
    return obj


def _subst(obj, values: dict):
    if isinstance(obj, str):
        return substitute(obj, values)
    if isinstance(obj, list):
        return [_subst(x, values) for x in obj]
    if isinstance(obj, dict):
        return {k: _subst(v, values) for k, v in obj.items()}
    return obj


def run_api_spec(spec: dict, *, base_url: str, values: dict, recorder: StepRecorder,
                 client: httpx.Client | None = None) -> Outcome:
    values = dict(values)
    owns = client is None
    client = client or httpx.Client(follow_redirects=True, timeout=30)
    n = 0
    try:
        for req in spec.get("requests", []):
            n += 1
            label = f'{req.get("method", "GET").upper()} {req["url"]}'
            try:
                resp = client.request(
                    req.get("method", "GET").upper(), urljoin(base_url, _subst(req["url"], values)),
                    headers=_subst(req.get("headers"), values), params=_subst(req.get("params"), values),
                    json=_subst(req.get("json"), values))
            except httpx.HTTPError as exc:  # environment problem, not a product verdict
                recorder.logs.append(StepLog(n, label, "failed", f"request error: {exc}"))
                return Outcome("error", f"{label}: request error: {exc}", recorder.logs, failure_type="test_issue")
            problems = []
            expected = req.get("expect_status", 200)
            if resp.status_code != int(expected):
                problems.append(f"status {resp.status_code}, expected {expected}")
            body = None
            if req.get("expect_json") or req.get("save"):
                try:
                    body = resp.json()
                except ValueError:
                    problems.append("response is not JSON")
            for path, want in (req.get("expect_json") or {}).items():
                try:
                    got = jget(body, path)
                except (KeyError, IndexError, ValueError, TypeError):
                    problems.append(f"{path} missing")
                    continue
                if got != want:
                    problems.append(f"{path} = {got!r}, expected {want!r}")
            if req.get("expect_contains") and req["expect_contains"] not in resp.text:
                problems.append(f'body lacks {req["expect_contains"]!r}')
            if not problems:
                for key, path in (req.get("save") or {}).items():
                    try:
                        values[key] = jget(body, path)
                    except (KeyError, IndexError, ValueError, TypeError):
                        problems.append(f"cannot save {key}: {path} missing")
            if problems:
                msg = "; ".join(problems)
                recorder.logs.append(StepLog(n, label, "failed", msg))
                return Outcome("failed", f"{label}: {msg}", recorder.logs, failure_type="product_defect")
            recorder.logs.append(StepLog(n, f"{label} -> {resp.status_code}", "passed"))
        return Outcome("passed", f"{n} API request(s) passed", recorder.logs)
    finally:
        if owns:
            client.close()
