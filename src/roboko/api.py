"""REST API + dashboard. Thin layer over services/runner/reports."""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import Depends, FastAPI, File, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, services
from .db import Case, Run, session_scope
from .llm import PROVIDERS, LLMError, build_router
from .reports import ai_summary, project_analytics, render_run_html
from .runner import create_run, execute_run, select_case_ids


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
    enabled: bool | None = None
    reset_recording: bool = False


class GenerateIn(BaseModel):
    max_cases: int = 20


class RunIn(BaseModel):
    mode: str = "auto"
    headless: bool = True
    heal: bool = True
    case_ids: list[int] | None = None
    test_type: str | None = None  # e.g. smoke -> quick sanity suite
    priority: str | None = None


def create_app() -> FastAPI:
    app = FastAPI(title="Roboko", version="0.1.0")
    app.mount("/artifacts", StaticFiles(directory=config.data_dir()), name="artifacts")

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
                    test_data=body.test_data or {}, source="manual")
        s.add(case)
        s.flush()
        return services.case_dict(case)

    @app.put("/api/cases/{cid}")
    def edit_case(cid: int, body: CaseIn, s: Session = Depends(get_session)):
        case = s.get(Case, cid)
        if case is None:
            raise LookupError(f"Case {cid} not found")
        data = body.model_dump(exclude={"reset_recording"}, exclude_none=True)
        for k, v in data.items():
            setattr(case, k, v)
        if body.reset_recording or {"steps", "expected"} & data.keys():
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
        run_id = create_run(pid, body.mode)
        case_ids = body.case_ids or select_case_ids(pid, test_type=body.test_type, priority=body.priority)
        threading.Thread(
            target=execute_run, args=(run_id,),
            kwargs={"headless": body.headless, "heal": body.heal, "case_ids": case_ids},
            daemon=True,
        ).start()
        return {"run_id": run_id}

    @app.get("/api/projects/{pid}/runs")
    def runs(pid: int, s: Session = Depends(get_session)):
        return [{"id": r.id, "status": r.status, "mode": r.mode, "started_at": r.started_at,
                 "finished_at": r.finished_at,
                 "passed": sum(x.status == "passed" for x in r.results), "total": len(r.results)}
                for r in reversed(services.get_project(s, pid).runs)]

    @app.get("/api/runs/{rid}")
    def run_detail(rid: int, s: Session = Depends(get_session)):
        run = s.get(Run, rid)
        if run is None:
            raise LookupError(f"Run {rid} not found")
        return {"id": run.id, "status": run.status, "mode": run.mode, "error": run.error,
                "results": [{"case_id": r.case_id, "title": r.case.title, "status": r.status,
                             "mode": r.mode, "duration": r.duration, "message": r.message,
                             "failure_type": r.failure_type, "defect": r.defect,
                             "steps": r.steps} for r in run.results]}

    @app.get("/api/runs/{rid}/report", response_class=HTMLResponse)
    def run_report(rid: int, s: Session = Depends(get_session)):
        return render_run_html(s, rid)

    @app.get("/api/projects/{pid}/analytics")
    def analytics(pid: int, s: Session = Depends(get_session)):
        services.get_project(s, pid)
        return project_analytics(s, pid)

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
