"""Command-line interface: `roboko --help`."""

from __future__ import annotations

from pathlib import Path

import typer
from sqlalchemy import select

from . import config, services
from .db import Project, Run, session_scope
from .reports import project_analytics, render_run_html
from .runner import create_run, execute_run, select_case_ids

app = typer.Typer(help="Roboko: AI web testing with record-and-replay.", no_args_is_help=True)


def _pid(s, name: str) -> int:
    p = s.scalar(select(Project).where(Project.name == name))
    if p is None:
        raise typer.BadParameter(f"No project named {name!r}")
    return p.id


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000):
    """Start the dashboard + API."""
    import uvicorn

    typer.echo(f"Roboko dashboard: http://{host}:{port}")
    uvicorn.run("roboko.api:app", host=host, port=port)


@app.command("project-create")
def project_create(name: str, url: str = "", username: str = "", password: str = "",
                   description: str = "", provider: str = "", model: str = "",
                   base_url: str = ""):
    """Create a project. --model auto picks the best-fit model per step."""
    creds = {k: v for k, v in (("username", username), ("password", password)) if v}
    llm = {k: v for k, v in (("provider", provider), ("model", model), ("base_url", base_url)) if v}
    with session_scope() as s:
        p = services.create_project(s, name, url, description, creds, llm)
        typer.echo(f"Created project {p.name} (id {p.id})")


@app.command("project-list")
def project_list():
    with session_scope() as s:
        for p in s.scalars(select(Project)):
            typer.echo(f"{p.id}\t{p.name}\t{p.base_url}\t{len(p.cases)} cases")


@app.command("add-doc")
def add_doc(project: str, path: Path):
    """Add a use-case document (pdf, xlsx, docx, csv, md, txt, ...)."""
    with session_scope() as s:
        doc = services.add_document(s, _pid(s, project), path.name, path.read_bytes())
        typer.echo(f"Added {doc.filename} ({len(doc.text)} chars)")


@app.command()
def generate(project: str, max_cases: int = 20):
    """Generate test cases from the project's documents using the configured LLM."""
    with session_scope() as s:
        for c in services.generate_for_project(s, _pid(s, project), max_cases=max_cases):
            typer.echo(f"+ [{c.priority}] {c.title}")


@app.command()
def run(project: str, mode: str = "auto", headed: bool = False, no_heal: bool = False,
        test_type: str = typer.Option("", help="e.g. smoke, regression, negative"),
        priority: str = typer.Option("", help="high | medium | low"),
        browser: str = typer.Option("chrome", help="chrome | firefox | edge (cross-browser)"),
        viewport: str = typer.Option("", help="e.g. 390x844 (responsive run)"),
        base_url: str = typer.Option("", help="override URL, e.g. production smoke test")):
    """Run tests (auto = replay recordings, AI-explore the rest). Exit code 1 if any test fails."""
    with session_scope() as s:
        pid = _pid(s, project)
    run_id = create_run(pid, mode, browser=browser, viewport=viewport)
    execute_run(run_id, headless=not headed, heal=not no_heal, base_url=base_url or None,
                case_ids=select_case_ids(pid, test_type=test_type or None, priority=priority or None))
    with session_scope() as s:
        out = config.data_dir() / "runs" / str(run_id)
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.html").write_text(render_run_html(s, run_id, prefix="../../"), encoding="utf-8")
        results = s.get(Run, run_id).results
        bad = [r for r in results if r.status in ("failed", "error")]
        bugs = sum(1 for r in results if r.defect)
        typer.echo(f"Run {run_id}: {len(results) - len(bad)}/{len(results)} passed, "
                   f"{bugs} product defect(s). Report: {out / 'report.html'}")
    if bad:
        raise typer.Exit(1)  # quality gate for CI


@app.command()
def plan(project: str, generate: bool = typer.Option(False, help="Let the AI tailor scope/pages/risks")):
    """Show (or AI-generate) the test plan: scope, environments, entry/exit criteria."""
    with session_scope() as s:
        pid = _pid(s, project)
        data = services.generate_plan_for_project(s, pid) if generate else services.update_plan(s, pid, {})
        typer.echo(data["document"])


@app.command()
def audit(project: str, pages: str = typer.Option("", help="comma-separated paths, e.g. /login,/cart"),
          headed: bool = False, browser: str = "chrome"):
    """Accessibility, performance, security (passive), UI and responsive audits; findings become defects."""
    from .audits import run_audit
    from .runner import default_page_factory

    with session_scope() as s:
        pid = _pid(s, project)
    run_id = run_audit(pid, lambda: default_page_factory(not headed, browser),
                       [p.strip() for p in pages.split(",")] if pages else None)
    with session_scope() as s:
        run = s.get(Run, run_id)
        typer.echo(f"Audit run {run_id} {run.status}: {run.summary}" + (f" {run.error}" if run.error else ""))


@app.command()
def defects(project: str, status: str = ""):
    """List tracked defects and their lifecycle state."""
    from .db import Defect

    with session_scope() as s:
        for d in s.scalars(select(Defect).where(Defect.project_id == _pid(s, project)).order_by(Defect.id)):
            if not status or d.status == status:
                typer.echo(f"#{d.id} [{d.status:8}] {d.severity:8} {d.category:13} {d.title[:90]}")


@app.command("signoff")
def signoff_cmd(project: str, uat_approve: str = typer.Option("", help="name of the UAT approver"),
                notes: str = "", no_url_check: bool = False):
    """Check exit criteria and record the go / no-go decision (exit code 1 on NO-GO)."""
    from . import signoff

    with session_scope() as s:
        row = signoff.record(s, _pid(s, project), uat_approved_by=uat_approve, notes=notes,
                             check_url=not no_url_check)
        for c in row.criteria:
            typer.echo(f"[{'x' if c['ok'] else ' '}] {c['name']}: {c['actual']} (target {c['target']})")
        typer.echo(f"\nDecision: {row.decision}")
        failed = row.decision != "GO"
    if failed:
        raise typer.Exit(1)


@app.command()
def discover(project: str, max_pages: int = 15, headed: bool = False):
    """Model-based: crawl the site, store its page graph, generate keyword path-coverage tests."""
    from .model import discover as run_discover
    from .runner import default_page_factory

    with session_scope() as s:
        pid = _pid(s, project)
    page = default_page_factory(not headed)
    try:
        with session_scope() as s:
            typer.echo(run_discover(s, pid, page, max_pages=max_pages))
    finally:
        page.close()


@app.command("import-feature")
def import_feature(project: str, path: Path):
    """Import a Gherkin .feature file as test cases (Scenario Outline -> data-driven)."""
    with session_scope() as s:
        for case in services.import_gherkin(s, _pid(s, project), path.read_text(encoding="utf-8")):
            typer.echo(f"+ [{case.approach}] {case.title} ({len(case.data_sets)} data rows)")


@app.command("export-feature")
def export_feature(project: str, out: Path = Path("features.feature")):
    """Export the project's test cases as Gherkin."""
    from .bdd import to_gherkin

    with session_scope() as s:
        cases = s.get(Project, _pid(s, project)).cases
        out.write_text("\n".join(to_gherkin(services.case_dict(c)) for c in cases), encoding="utf-8")
        typer.echo(f"Wrote {len(cases)} scenario(s) to {out}")


@app.command()
def strategy(project: str):
    """Show which approach ladder each case uses (and the AI's reason for choosing it)."""
    from .strategy import explain

    with session_scope() as s:
        for c in s.get(Project, _pid(s, project)).cases:
            typer.echo(f"{c.title[:50]:50} {explain(services.case_dict(c), c.recording is not None)}")


@app.command()
def autopilot(project: str, max_cases: int = 20):
    """Do the whole job: plan and write cases if needed, test, audit, decide GO / NO-GO."""
    from .autopilot import autopilot as run_autopilot

    with session_scope() as s:
        pid = _pid(s, project)
    run_autopilot(pid, say=typer.echo, max_cases=max_cases)


@app.command("allow-data-changes")
def allow_data_changes(project: str, off: bool = False):
    """Permit tests that create/edit/delete data (use a test account or staging)."""
    with session_scope() as s:
        services.update_plan(s, _pid(s, project), {"allow_data_changes": not off})
        typer.echo(f"Data-changing tests {'blocked' if off else 'allowed'}")


@app.command("exclude-run")
def exclude_run(project: str, run_ids: str, reason: str = "broken by the test tool", undo: bool = False):
    """Leave runs (e.g. "2,3,5") out of pass rate, trend and sign-off. They stay in history."""
    with session_scope() as s:
        pid = _pid(s, project)
        excluded = dict(services.get_plan(s, pid)["plan"].get("excluded_runs") or {})
        for rid in (x.strip() for x in run_ids.split(",") if x.strip()):
            if undo:
                excluded.pop(rid, None)
            else:
                excluded[rid] = reason
        services.update_plan(s, pid, {"excluded_runs": excluded})
        typer.echo(f"Excluded runs: {', '.join(sorted(excluded, key=int)) or 'none'}")


@app.command()
def guide(project: str, text: str = typer.Argument("", help="new guide; omit to show the current one")):
    """Standing instructions the AI tester follows in every test of this project."""
    with session_scope() as s:
        pid = _pid(s, project)
        if text:
            services.update_plan(s, pid, {"guide": text})
        typer.echo(services.get_plan(s, pid)["plan"]["guide"] or "(no guide)")


@app.command()
def feedback(result_id: int, verdict: str, note: str = typer.Argument("", help="why")):
    """Correct a result (passed|failed). The tester remembers it."""
    with session_scope() as s:
        typer.echo(services.give_feedback(s, result_id, verdict, note)["lesson"])


@app.command()
def lessons(project: str):
    """What the tester has learned on this project."""
    with session_scope() as s:
        for item in services.get_plan(s, _pid(s, project))["plan"]["lessons"]:
            typer.echo(f"[{item['source']:5} {item['score']:+d}] {item['text']}")


@app.command("set-llm")
def set_llm(project: str, provider: str = "", model: str = "", generate: str = "",
            agent: str = "", analyze: str = "", base_url: str = ""):
    """Change a project's LLM. Per-step overrides: --generate/--agent/--analyze (model id or auto)."""
    with session_scope() as s:
        p = s.get(Project, _pid(s, project))
        llm = dict(p.llm or {})
        for key, val in (("provider", provider), ("model", model), ("base_url", base_url)):
            if val:
                llm[key] = val
        steps = {**llm.get("models", {}), **{k: v for k, v in
                 (("generate", generate), ("agent", agent), ("analyze", analyze)) if v}}
        if steps:
            llm["models"] = steps
        p.llm = llm
        typer.echo(f"LLM settings: {llm}")


@app.command()
def models(project: str):
    """Show which model each step (generate / agent / analyze) uses; resolves 'auto'."""
    from .llm import build_router

    with session_scope() as s:
        p = s.get(Project, _pid(s, project))
        for role, model in build_router(p.llm).describe().items():
            typer.echo(f"{role:9} {model}")


@app.command()
def analytics(project: str):
    """Print pass rate, flaky tests and top failures."""
    import json

    with session_scope() as s:
        typer.echo(json.dumps(project_analytics(s, _pid(s, project)), indent=2))
