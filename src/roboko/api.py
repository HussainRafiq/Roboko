"""REST API + dashboard. Thin layer over services/runner/reports."""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import Depends, FastAPI, File, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, services, signoff
from .db import Case, Defect, Run, Signoff, session_scope
from .llm import PROVIDERS, LLMError, build_router
from .reports import ai_summary, project_analytics, render_run_html
from .runner import create_run, execute_run, select_case_ids
from .security import protect


def get_session():
    with session_scope() as s:
        yield s


class ProjectIn(BaseModel):
    name: str | None = None
    base_url: str | None = None
    description: str | None = None
    credentials: dict | None = None
    llm: dict | None = None


class CaseIn(BaseModel):
    title: str | None = None
    description: str | None = None
    steps: list[str] | None = None
    expected: str | None = None
    priority: str | None = None
    test_type: str | None = None
    requirement_ref: str | None = None
    preconditions: list[str] | None = None
    test_data: dict | None = None
    approach: str | None = None
    keywords: str | None = None
    data_sets: list[dict] | None = None
    api_spec: dict | None = None
    enabled: bool | None = None
    reset_recording: bool = False


class AuditIn(BaseModel):
    paths: list[str] | None = None
    viewports: list[str] | None = None
    headless: bool = True
    browser: str = "chrome"


class SignoffIn(BaseModel):
    uat_approved_by: str = ""
    notes: str = ""


class DefectIn(BaseModel):
    status: str


class GenerateIn(BaseModel):
    max_cases: int = 20


class RunIn(BaseModel):
    mode: str = "auto"
    headless: bool = True
    heal: bool = True
    case_ids: list[int] | None = None
    browser: str = "chrome"
    viewport: str = ""
    base_url: str | None = None
    test_type: str | None = None  # e.g. smoke -> quick sanity suite
    priority: str | None = None


def create_app() -> FastAPI:
    app = FastAPI(title="Roboko", version="0.1.0")
    # only run evidence is public: never the data folder itself (it holds the database)
    runs_dir = config.data_dir() / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/artifacts/runs", StaticFiles(directory=runs_dir), name="artifacts")
    protect(app)

    @app.exception_handler(LookupError)
    async def _nf(_, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ValueError)
    async def _bad(_, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(LLMError)
    async def _llm(_, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": f"LLM error: {exc}"}, status_code=502)

    @app.get("/", response_class=HTMLResponse)
    def dashboard():
        return FileResponse(Path(__file__).parent / "web" / "index.html")

    @app.get("/api/providers")
    def providers():
        return sorted(PROVIDERS)

    # ---- projects
    @app.get("/api/projects")
    def list_projects(s: Session = Depends(get_session)):
        from .db import Project
        return [services.project_dict(p) for p in s.scalars(select(Project).order_by(Project.id))]

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn, s: Session = Depends(get_session)):
        if not body.name:
            raise ValueError("name is required")
        p = services.create_project(s, body.name, body.base_url or "", body.description or "",
                                    body.credentials, body.llm)
        return services.project_dict(p)

    @app.get("/api/projects/{pid}")
    def get_project(pid: int, s: Session = Depends(get_session)):
        return services.project_dict(services.get_project(s, pid))

    @app.put("/api/projects/{pid}")
    def update_project(pid: int, body: ProjectIn, s: Session = Depends(get_session)):
        return services.project_dict(services.update_project(s, pid, **body.model_dump()))

    @app.delete("/api/projects/{pid}", status_code=204)
    def delete_project(pid: int, s: Session = Depends(get_session)):
        s.delete(services.get_project(s, pid))

    # ---- documents
    @app.post("/api/projects/{pid}/documents", status_code=201)
    async def upload(pid: int, file: UploadFile = File(...), s: Session = Depends(get_session)):
        doc = services.add_document(s, pid, file.filename or "upload.txt", await file.read())
        return {"id": doc.id, "filename": doc.filename, "chars": len(doc.text)}

    @app.post("/api/projects/{pid}/documents/text", status_code=201)
    def add_text_doc(pid: int, body: dict, s: Session = Depends(get_session)):
        doc = services.add_document(s, pid, (body.get("name") or "pasted.md"),
                                    (body.get("text") or "").encode("utf-8"))
        return {"id": doc.id, "filename": doc.filename, "chars": len(doc.text)}

    @app.delete("/api/documents/{did}", status_code=204)
    def delete_document(did: int, s: Session = Depends(get_session)):
        from .db import Document
        doc = s.get(Document, did)
        if doc:
            s.delete(doc)

    @app.get("/api/projects/{pid}/gherkin", response_class=PlainTextResponse)
    def gherkin_all(pid: int, s: Session = Depends(get_session)):
        from .bdd import to_gherkin
        return "\n".join(to_gherkin(services.case_dict(c)) for c in services.get_project(s, pid).cases)

    @app.get("/api/projects/{pid}/documents")
    def documents(pid: int, s: Session = Depends(get_session)):
        return [{"id": d.id, "filename": d.filename, "chars": len(d.text)}
                for d in services.get_project(s, pid).documents]

    # ---- cases
    @app.post("/api/projects/{pid}/generate")
    def generate(pid: int, body: GenerateIn, s: Session = Depends(get_session)):
        return [services.case_dict(c) for c in
                services.generate_for_project(s, pid, max_cases=body.max_cases)]

    @app.get("/api/projects/{pid}/cases")
    def cases(pid: int, s: Session = Depends(get_session)):
        return [services.case_dict(c) for c in services.get_project(s, pid).cases]

    @app.post("/api/projects/{pid}/cases", status_code=201)
    def add_case(pid: int, body: CaseIn, s: Session = Depends(get_session)):
        services.get_project(s, pid)
        case = Case(project_id=pid, title=body.title or "Untitled", description=body.description or "",
                    steps=body.steps or [], expected=body.expected or "",
                    priority=body.priority or "medium", test_type=body.test_type or "functional",
                    requirement_ref=body.requirement_ref or "", preconditions=body.preconditions or [],
                    test_data=body.test_data or {}, approach=body.approach or ("keyword" if body.keywords else "auto"),
                    keywords=body.keywords or "", data_sets=body.data_sets or [], api_spec=body.api_spec,
                    source="manual")
        s.add(case)
        s.flush()
        return services.case_dict(case)

    @app.put("/api/cases/{cid}")
    def edit_case(cid: int, body: CaseIn, s: Session = Depends(get_session)):
        case = s.get(Case, cid)
        if case is None:
            raise LookupError(f"Case {cid} not found")
        data = body.model_dump(exclude={"reset_recording"}, exclude_none=True)
        intent_changed = any(k in data and getattr(case, k) != data[k]
                             for k in ("steps", "expected", "keywords", "preconditions"))
        for k, v in data.items():
            setattr(case, k, v)
        if body.reset_recording or intent_changed:
            case.recording = None  # edited intent invalidates the old recording
        return services.case_dict(case)

    @app.delete("/api/cases/{cid}", status_code=204)
    def delete_case(cid: int, s: Session = Depends(get_session)):
        case = s.get(Case, cid)
        if case:
            s.delete(case)

    # ---- runs and reports
    @app.post("/api/projects/{pid}/runs", status_code=202)
    def start_run(pid: int, body: RunIn):
        run_id = create_run(pid, body.mode, browser=body.browser, viewport=body.viewport)
        case_ids = body.case_ids or select_case_ids(pid, test_type=body.test_type, priority=body.priority)
        threading.Thread(
            target=execute_run, args=(run_id,),
            kwargs={"headless": body.headless, "heal": body.heal, "case_ids": case_ids, "base_url": body.base_url},
            daemon=True,
        ).start()
        return {"run_id": run_id}

    @app.get("/api/projects/{pid}/runs")
    def runs(pid: int, s: Session = Depends(get_session)):
        return [{"id": r.id, "status": r.status, "mode": r.mode, "started_at": r.started_at,
                 "finished_at": r.finished_at, "browser": r.browser, "viewport": r.viewport,
                 "summary": r.summary, "error": r.error,
                 "excluded": ((services.get_project(s, pid).plan or {}).get("excluded_runs") or {}).get(str(r.id), ""),
                 "passed": sum(x.status == "passed" for x in r.results), "total": len(r.results)}
                for r in reversed(services.get_project(s, pid).runs)]

    @app.get("/api/runs/{rid}")
    def run_detail(rid: int, s: Session = Depends(get_session)):
        run = s.get(Run, rid)
        if run is None:
            raise LookupError(f"Run {rid} not found")
        return {"id": run.id, "status": run.status, "mode": run.mode, "error": run.error,
                "browser": run.browser, "viewport": run.viewport, "summary": run.summary,
                "started_at": run.started_at, "finished_at": run.finished_at,
                "results": [{"id": r.id, "case_id": r.case_id, "title": r.case.title, "status": r.status,
                             "approach": r.approach, "dataset": r.dataset, "mode": r.mode, "duration": r.duration, "message": r.message,
                             "failure_type": r.failure_type, "defect": r.defect,
                             "steps": r.steps} for r in run.results]}

    @app.get("/api/runs/{rid}/report", response_class=HTMLResponse)
    def run_report(rid: int, s: Session = Depends(get_session)):
        return render_run_html(s, rid)

    @app.get("/api/projects/{pid}/analytics")
    def analytics(pid: int, s: Session = Depends(get_session)):
        services.get_project(s, pid)
        return project_analytics(s, pid)

    # ---- plan, audits, defects, sign-off
    @app.get("/api/projects/{pid}/plan")
    def get_plan(pid: int, s: Session = Depends(get_session)):
        return services.get_plan(s, pid)

    @app.put("/api/projects/{pid}/plan")
    def put_plan(pid: int, body: dict, s: Session = Depends(get_session)):
        return services.update_plan(s, pid, body)

    @app.post("/api/projects/{pid}/plan/generate")
    def gen_plan(pid: int, s: Session = Depends(get_session)):
        return services.generate_plan_for_project(s, pid)

    @app.post("/api/projects/{pid}/audit", status_code=202)
    def start_audit(pid: int, body: AuditIn, s: Session = Depends(get_session)):
        from .audits import run_audit
        from .runner import default_page_factory

        services.get_project(s, pid)
        threading.Thread(
            target=run_audit,
            args=(pid, lambda: default_page_factory(body.headless, body.browser), body.paths, body.viewports),
            daemon=True,
        ).start()
        return {"started": True}

    @app.get("/api/projects/{pid}/defects")
    def defects(pid: int, status: str | None = None, s: Session = Depends(get_session)):
        q = select(Defect).where(Defect.project_id == pid).order_by(Defect.id.desc())
        return [services.defect_dict(d) for d in s.scalars(q) if not status or d.status == status]

    @app.put("/api/defects/{did}")
    def set_defect(did: int, body: DefectIn, s: Session = Depends(get_session)):
        d = s.get(Defect, did)
        if d is None:
            raise LookupError(f"Defect {did} not found")
        if body.status not in ("open", "closed", "reopened"):
            raise ValueError("status must be open, closed or reopened")
        d.status = body.status
        return services.defect_dict(d)

    @app.get("/api/projects/{pid}/signoff")
    def get_signoff(pid: int, s: Session = Depends(get_session)):
        services.get_project(s, pid)
        return signoff.evaluate(s, pid)

    @app.post("/api/projects/{pid}/signoff", status_code=201)
    def post_signoff(pid: int, body: SignoffIn, s: Session = Depends(get_session)):
        services.get_project(s, pid)
        row = signoff.record(s, pid, uat_approved_by=body.uat_approved_by, notes=body.notes)
        return {"id": row.id, "decision": row.decision, "criteria": row.criteria}

    @app.get("/api/projects/{pid}/signoffs")
    def signoffs(pid: int, s: Session = Depends(get_session)):
        rows = s.scalars(select(Signoff).where(Signoff.project_id == pid).order_by(Signoff.id.desc()))
        return [{"id": r.id, "decision": r.decision, "uat_approved_by": r.uat_approved_by,
                 "notes": r.notes, "created_at": r.created_at} for r in rows]

    # ---- testing approaches
    @app.get("/api/approaches")
    def approaches():
        from .approaches import APPROACHES
        return {n: a.description for n, a in APPROACHES.items()}

    @app.get("/api/projects/{pid}/strategy")
    def strategy(pid: int, s: Session = Depends(get_session)):
        """Which approach ladder each case will use, and why."""
        from .strategy import explain
        return [{"case_id": c.id, "title": c.title, "approach": c.approach,
                 "plan": explain(services.case_dict(c), c.recording is not None)}
                for c in services.get_project(s, pid).cases]

    @app.get("/api/cases/{cid}/gherkin", response_class=PlainTextResponse)
    def gherkin(cid: int, s: Session = Depends(get_session)):
        from .bdd import to_gherkin
        case = s.get(Case, cid)
        if case is None:
            raise LookupError(f"Case {cid} not found")
        return to_gherkin(services.case_dict(case))

    @app.post("/api/projects/{pid}/import/gherkin", status_code=201)
    async def import_gherkin(pid: int, file: UploadFile = File(...), s: Session = Depends(get_session)):
        created = services.import_gherkin(s, pid, (await file.read()).decode("utf-8", errors="replace"))
        return [services.case_dict(c) for c in created]

    @app.post("/api/projects/{pid}/discover", status_code=202)
    def discover_site(pid: int, max_pages: int = 15):
        from .model import discover
        from .runner import default_page_factory

        def work():
            page = default_page_factory(True)
            try:
                with session_scope() as s:
                    discover(s, pid, page, max_pages=max_pages)
            finally:
                page.close()
        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    @app.post("/api/projects/{pid}/autopilot", status_code=202)
    def start_autopilot(pid: int, s: Session = Depends(get_session)):
        from .autopilot import autopilot

        services.get_project(s, pid)
        threading.Thread(target=autopilot, args=(pid,), daemon=True).start()
        return {"started": True}

    @app.post("/api/results/{rid}/feedback")
    def feedback(rid: int, body: dict, s: Session = Depends(get_session)):
        return services.give_feedback(s, rid, body.get("verdict", ""), body.get("note", ""))

    @app.get("/api/projects/{pid}/lessons")
    def lessons(pid: int, s: Session = Depends(get_session)):
        return services.get_plan(s, pid)["plan"]["lessons"]

    @app.get("/api/projects/{pid}/models")
    def models(pid: int, s: Session = Depends(get_session)):
        """Which model each process step (generate / agent / analyze) will use."""
        return build_router(services.get_project(s, pid).llm).describe()

    @app.post("/api/projects/{pid}/analytics/ai")
    def analytics_ai(pid: int, s: Session = Depends(get_session)):
        p = services.get_project(s, pid)
        return {"summary": ai_summary(build_router(p.llm), project_analytics(s, pid))}

    return app


app = create_app()
