"""Runs all registered checks over a list of pages and viewports, then syncs defects."""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urljoin

from ..browser import BrowserInspector, Page
from ..db import Project, Run, session_scope, utcnow
from ..defects import sync_audit_defects
from .base import CHECKS, AuditContext, Finding

VIEWPORTS = {"desktop": (1366, 900), "tablet": (768, 1024), "mobile": (375, 812)}


def audit_page(page: Page, url: str, viewports: list[str], targets: dict) -> list[Finding]:
    if not isinstance(page, BrowserInspector):
        raise TypeError("This browser backend cannot run audits (needs BrowserInspector).")
    findings: list[Finding] = []
    for i, name in enumerate(viewports):
        width, height = VIEWPORTS.get(name, VIEWPORTS["desktop"])
        page.set_viewport(width, height)
        page.goto(url)
        ctx = AuditContext(page, page, url, name, targets)
        for check in CHECKS:
            if i == 0 or check.per_viewport:
                try:
                    findings += check.run(ctx)
                except Exception as exc:  # one failing check must not abort the audit
                    findings.append(Finding(check.category or "ui", "check-error", "trivial", url,
                                            f"{type(check).__name__} crashed: {exc}"))
    return findings


def run_audit(project_id: int, page_factory: Callable[[], Page], paths: list[str] | None = None,
              viewports: list[str] | None = None) -> int:
    """Audit the project's pages. Returns the run id; findings become tracked defects."""
    with session_scope() as s:
        p = s.get(Project, project_id)
        plan = p.plan or {}
        base, targets = p.base_url, plan.get("perf_targets", {})
        paths = paths or plan.get("pages") or [""]
        viewports = viewports or plan.get("viewports") or ["desktop", "tablet", "mobile"]
        run = Run(project_id=project_id, mode="audit", status="running")
        s.add(run)
        s.flush()
        run_id = run.id
    urls = [urljoin(base, path) for path in paths]
    page = page_factory()
    findings: list[Finding] = []
    error = ""
    try:
        for url in urls:
            findings += audit_page(page, url, viewports, targets)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    with session_scope() as s:
        run = s.get(Run, run_id)
        if not error:
            sync_audit_defects(s, project_id, urls, findings)
        by_cat: dict[str, int] = {}
        for f in findings:
            by_cat[f.category] = by_cat.get(f.category, 0) + 1
        run.summary = {"pages": urls, "viewports": viewports, "findings": len(findings), "by_category": by_cat}
        run.status, run.error, run.finished_at = ("error" if error else "done"), error, utcnow()
    return run_id
