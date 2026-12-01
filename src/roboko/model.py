"""Model-based testing: discover the app's page graph, then generate path-coverage tests from it.

The crawl builds states (pages) and transitions (links). Every state gets a "page loads" test and
every transition a "navigation works" test, written as deterministic keyword scripts (no AI, no cost).
"""

from __future__ import annotations

from collections import deque
from urllib.parse import urldefrag, urljoin, urlparse

from sqlalchemy.orm import Session

from .browser import Page
from .db import Case, Project

SKIP_SUFFIXES = (".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".csv", ".xlsx", ".docx", ".exe")


def _path(url: str) -> str:
    parsed = urlparse(url)
    return (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")


def _norm(url: str) -> str:
    url = urldefrag(url)[0]
    return url + "/" if not urlparse(url).path else url


def crawl(page: Page, base_url: str, *, max_pages: int = 15, max_edges_per_page: int = 12) -> dict:
    """BFS over same-origin links. Returns {"nodes": [{path, title}], "edges": [{from, to, text}]}."""
    origin = urlparse(base_url).netloc
    start = _norm(base_url)
    queue, seen, nodes, edges = deque([start]), {start}, [], []
    while queue and len(nodes) < max_pages:
        url = queue.popleft()
        try:
            page.goto(url)
            snap = page.snapshot()
        except Exception:  # unreachable page: skip it, keep exploring
            continue
        nodes.append({"path": _path(url), "title": snap.get("title", "")})
        added = 0
        for el in snap["elements"]:
            href = el.get("href") or ""
            if el.get("tag") != "a" or not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
                continue
            target = _norm(urljoin(url, href))
            parsed = urlparse(target)
            if parsed.netloc != origin or parsed.path.lower().endswith(SKIP_SUFFIXES) or target == url:
                continue
            text = (el.get("label") or el.get("text") or "").strip()
            if text and added < max_edges_per_page and not any(e["from"] == _path(url) and e["to"] == _path(target)
                                                               for e in edges):
                edges.append({"from": _path(url), "to": _path(target), "text": text})
                added += 1
            if target not in seen and len(seen) < max_pages * 3:
                seen.add(target)
                queue.append(target)
    return {"nodes": nodes, "edges": edges}


def generate_model_cases(model: dict) -> list[dict]:
    """State + transition coverage as keyword scripts."""
    cases = []
    for node in model["nodes"]:
        cases.append({
            "title": f"Page loads: {node['path']}", "test_type": "smoke", "priority": "medium",
            "requirement_ref": "navigation", "expected": f"Page {node['path']} opens",
            "steps": [f"Open {node['path']}"],
            "keywords": f'Open "{node["path"]}"\nExpect url contains "{node["path"].split("?")[0]}"',
        })
    for edge in model["edges"]:
        if '"' in edge["text"]:
            continue
        cases.append({
            "title": f"Navigate {edge['from']} -> {edge['to']} via \"{edge['text'][:40]}\"",
            "test_type": "regression", "priority": "low", "requirement_ref": "navigation",
            "expected": f"Link goes to {edge['to']}",
            "steps": [f"Open {edge['from']}", f'Click link "{edge["text"]}"'],
            "keywords": (f'Open "{edge["from"]}"\nClick link "{edge["text"]}"\n'
                         f'Expect url contains "{edge["to"].split("?")[0]}"'),
        })
    return cases


def discover(s: Session, project_id: int, page: Page, *, max_pages: int = 15) -> dict:
    """Crawl, store the model in the plan (and its pages for audits), add the generated cases."""
    p = s.get(Project, project_id)
    model = crawl(page, p.base_url, max_pages=max_pages)
    existing = {c.title for c in p.cases}
    created = 0
    for item in generate_model_cases(model):
        if item["title"] in existing:
            continue
        s.add(Case(project_id=p.id, approach="keyword", source="model",
                   approach_reason="Deterministic path-coverage test from the crawled page model.", **item))
        created += 1
    p.plan = {**(p.plan or {}), "site_model": model, "pages": [n["path"] for n in model["nodes"]]}
    s.flush()
    return {"pages": len(model["nodes"]), "links": len(model["edges"]), "cases_created": created}
