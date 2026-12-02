"""Application use-cases shared by the REST API and the CLI (neither contains business logic)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Case, Defect, Document, Project, Result, utcnow
from .generator import generate_cases
from .ingest import extract_text
from .learning import add as add_lessons
from .llm import LLMClient, LLMRouter, build_router, resolve
from .plan import generate_plan, merged_plan, render_plan_markdown

MASK = "***"


def project_dict(p: Project, *, mask: bool = True) -> dict:
    creds = {k: MASK for k in (p.credentials or {})} if mask else dict(p.credentials or {})
    llm = {k: v for k, v in (p.llm or {}).items() if k != "api_key"}
    return {"id": p.id, "name": p.name, "base_url": p.base_url, "description": p.description,
            "credentials": creds, "llm": llm, "cases": len(p.cases), "runs": len(p.runs)}


def case_dict(c: Case) -> dict:
    return {"id": c.id, "project_id": c.project_id, "title": c.title, "description": c.description,
            "steps": c.steps, "expected": c.expected, "priority": c.priority, "test_type": c.test_type,
            "requirement_ref": c.requirement_ref, "preconditions": c.preconditions,
            "test_data": c.test_data, "approach": c.approach,
            "approach_reason": c.approach_reason, "data_sets": c.data_sets, "api_spec": c.api_spec,
            "keywords": c.keywords, "source": c.source,
            "enabled": c.enabled, "recorded": c.recording is not None}


def get_project(s: Session, project_id: int) -> Project:
    p = s.get(Project, project_id)
    if p is None:
        raise LookupError(f"Project {project_id} not found")
    return p


def create_project(s: Session, name: str, base_url: str = "", description: str = "",
                   credentials: dict | None = None, llm: dict | None = None) -> Project:
    if s.scalar(select(Project).where(Project.name == name)):
        raise ValueError(f"Project {name!r} already exists")
    p = Project(name=name, base_url=base_url, description=description,
                credentials=credentials or {}, llm=llm or {})
    s.add(p)
    s.flush()
    return p


def update_project(s: Session, project_id: int, **fields) -> Project:
    p = get_project(s, project_id)
    for key in ("name", "base_url", "description", "llm"):
        if fields.get(key) is not None:
            setattr(p, key, fields[key])
    if fields.get("credentials") is not None:
        merged = dict(p.credentials or {})
        for k, v in fields["credentials"].items():
            if v != MASK:  # the UI sends back masked values untouched
                merged[k] = v
        p.credentials = {k: v for k, v in merged.items() if k in fields["credentials"]}
    return p


def add_document(s: Session, project_id: int, filename: str, data: bytes) -> Document:
    get_project(s, project_id)
    doc = Document(project_id=project_id, filename=filename, text=extract_text(filename, data))
    s.add(doc)
    s.flush()
    return doc


def generate_for_project(s: Session, project_id: int, *, max_cases: int = 20,
                         client: LLMClient | LLMRouter | None = None) -> list[Case]:
    p = get_project(s, project_id)
    texts = [d.text for d in p.documents]
    if not texts:
        raise ValueError("Upload at least one use-case document first.")
    client = resolve(client or build_router(p.llm), "generate")
    context = f"{p.name} - {p.description} (URL: {p.base_url})"
    existing = {c.title.lower() for c in p.cases}
    created = []
    for g in generate_cases(client, texts, app_context=context, max_cases=max_cases):
        if g.title.lower() in existing:
            continue
        case = Case(project_id=p.id, title=g.title, description=g.description, steps=g.steps,
                    expected=g.expected, priority=g.priority, test_type=g.test_type,
                    requirement_ref=g.requirement_ref, preconditions=g.preconditions,
                    test_data=g.test_data, approach=g.approach, approach_reason=g.approach_reason,
                    api_spec=g.api_spec, data_sets=g.data_sets, source="ai")
        s.add(case)
        created.append(case)
    s.flush()
    return created


def get_plan(s: Session, project_id: int) -> dict:
    p = get_project(s, project_id)
    return {"plan": merged_plan(p.plan), "document": p.plan_doc}


def update_plan(s: Session, project_id: int, changes: dict) -> dict:
    p = get_project(s, project_id)
    p.plan = {**(p.plan or {}), **changes}
    p.plan_doc = render_plan_markdown(p.name, p.base_url, merged_plan(p.plan))
    return get_plan(s, project_id)


def generate_plan_for_project(s: Session, project_id: int,
                              client: LLMClient | LLMRouter | None = None) -> dict:
    p = get_project(s, project_id)
    client = resolve(client or build_router(p.llm), "generate")
    p.plan = generate_plan(client, p.name, p.base_url, [d.text for d in p.documents], p.plan)
    p.plan_doc = render_plan_markdown(p.name, p.base_url, merged_plan(p.plan))
    return get_plan(s, project_id)


def defect_dict(d) -> dict:
    return {"id": d.id, "source": d.source, "category": d.category, "title": d.title,
            "severity": d.severity, "status": d.status, "reopen_count": d.reopen_count,
            "report": d.report, "created_at": d.created_at, "closed_at": d.closed_at}


def import_gherkin(s: Session, project_id: int, text: str) -> list[Case]:
    """Create cases from a .feature file. Fully keyword-shaped scenarios run with no AI."""
    from .bdd import from_gherkin

    p = get_project(s, project_id)
    existing = {c.title.lower() for c in p.cases}
    created = []
    for item in from_gherkin(text):
        if item["title"].lower() in existing:
            continue
        runnable = bool(item["keywords"])
        case = Case(project_id=p.id, source="bdd", approach="keyword" if runnable else "ui",
                    approach_reason=("Every step is a known keyword: runs deterministically, no AI."
                                     if runnable else "Plain-English steps: the AI agent executes them."),
                    test_type="functional", **item)
        s.add(case)
        created.append(case)
    s.flush()
    return created


def give_feedback(s: Session, result_id: int, verdict: str, note: str = "") -> dict:
    """A person says what the right verdict was. It fixes the report and teaches the tester."""
    if verdict not in ("passed", "failed"):
        raise ValueError("verdict must be 'passed' or 'failed'")
    result = s.get(Result, result_id)
    if result is None:
        raise LookupError(f"Result {result_id} not found")
    case = s.get(Case, result.case_id)
    project = get_project(s, case.project_id)
    was = result.status
    lesson = (f"A person reviewed '{case.title}': the tool said {was}, the correct verdict is {verdict}."
              + (f" Reason: {note.strip()}" if note.strip() else ""))
    lessons = add_lessons((project.plan or {}).get("lessons") or [], [lesson], case=case.title, source="human")
    project.plan = {**(project.plan or {}), "lessons": lessons, "designs": {}}  # re-think the checks
    result.status = verdict
    result.message = f"Corrected by a person ({was} -> {verdict}). {note.strip()} | {result.message}"
    if verdict == "passed":
        result.failure_type, result.defect = "", None
        for d in s.query(Defect).filter(Defect.case_id == case.id, Defect.status != "closed"):
            d.status, d.closed_at = "closed", utcnow()
    else:
        result.failure_type = "product_defect"
        case.recording = None  # a script that led to a wrong pass must not be replayed
    return {"result_id": result.id, "status": result.status, "lesson": lesson}
