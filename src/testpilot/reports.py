"""Analytics and HTML reporting. Pure read-side logic over the database."""

from __future__ import annotations

from collections import Counter, defaultdict

from jinja2 import Environment, select_autoescape
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Case, Result, Run
from .llm import LLMClient, LLMRouter, resolve

RECENT = 10


def _rate(passed: int, total: int) -> float:
    return round(100 * passed / total, 1) if total else 0.0


def project_analytics(s: Session, project_id: int) -> dict:
    runs = list(s.scalars(select(Run).where(Run.project_id == project_id).order_by(Run.id)))
    cases = {c.id: c for c in s.scalars(select(Case).where(Case.project_id == project_id))}
    results = list(s.scalars(
        select(Result).join(Run).where(Run.project_id == project_id).order_by(Result.id)
    ))
    counted = [r for r in results if r.status != "skipped"]

    per_case: dict[int, list[Result]] = defaultdict(list)
    for r in counted:
        per_case[r.case_id].append(r)

    case_stats = []
    for cid, rs in per_case.items():
        recent = [r.status for r in rs[-RECENT:]]
        case_stats.append({
            "case_id": cid,
            "title": cases[cid].title if cid in cases else f"#{cid}",
            "runs": len(rs),
            "pass_rate": _rate(sum(r.status == "passed" for r in rs), len(rs)),
            "avg_duration": round(sum(r.duration for r in rs) / len(rs), 1),
            "last_status": rs[-1].status,
            "flaky": "passed" in recent and any(x != "passed" for x in recent),
            "recorded": bool(cases.get(cid) and cases[cid].recording),
        })

    by_run: dict[int, list[Result]] = defaultdict(list)
    for r in counted:
        by_run[r.run_id].append(r)
    trend = [{
        "run_id": run.id, "started_at": run.started_at.isoformat(),
        "total": len(by_run[run.id]),
        "pass_rate": _rate(sum(r.status == "passed" for r in by_run[run.id]), len(by_run[run.id])),
    } for run in runs[-20:]]

    failures = Counter(r.message.split(":")[0][:120] for r in counted if r.status != "passed")
    return {
        "total_cases": len(cases),
        "recorded_cases": sum(bool(c.recording) for c in cases.values()),
        "total_runs": len(runs),
        "total_results": len(counted),
        "pass_rate": _rate(sum(r.status == "passed" for r in counted), len(counted)),
        "by_mode": dict(Counter(r.mode for r in counted)),
        "trend": trend,
        "cases": sorted(case_stats, key=lambda c: c["pass_rate"]),
        "top_failures": failures.most_common(5),
        "flaky_cases": [c["title"] for c in case_stats if c["flaky"]],
    }


def ai_summary(client: LLMClient | LLMRouter, analytics: dict) -> str:
    system = "You are a QA lead. Summarise test health in <=150 words: risks, flaky tests, next actions."
    return resolve(client, "analyze").complete(system, str(analytics), temperature=0.3, max_tokens=500)


_TEMPLATE = """<!doctype html><html><head><meta charset="utf-8"><title>TestPilot run {{ run.id }}</title>
<style>body{font:14px system-ui;margin:2rem auto;max-width:960px;padding:0 1rem}
.passed{color:#15803d}.failed,.error{color:#b91c1c}.skipped{color:#a16207}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:6px;text-align:left}
details{margin:.3rem 0}img{max-width:420px;border:1px solid #ddd}</style></head><body>
<h1>Run #{{ run.id }} <small>({{ run.mode }}, {{ run.status }})</small></h1>
<p>{{ passed }}/{{ results|length }} passed &middot; pass rate {{ rate }}%</p>
{% if run.error %}<p class="error">{{ run.error }}</p>{% endif %}
<table><tr><th>Test case</th><th>Status</th><th>Mode</th><th>Time</th></tr>
{% for r in results %}<tr><td>{{ r.case.title }}</td><td class="{{ r.status }}">{{ r.status }}</td>
<td>{{ r.mode }}</td><td>{{ '%.1f'|format(r.duration) }}s</td></tr>
<tr><td colspan="4"><details><summary>{{ r.message or 'steps' }}</summary><ol>
{% for st in r.steps %}<li class="{{ st.status }}">{{ st.description }}
{% if st.error %}<em> - {{ st.error }}</em>{% endif %}
{% if st.screenshot %}<br><a href="{{ prefix }}{{ st.screenshot }}"><img loading="lazy" src="{{ prefix }}{{ st.screenshot }}"></a>{% endif %}
</li>{% endfor %}</ol></details></td></tr>{% endfor %}</table></body></html>"""

_env = Environment(autoescape=select_autoescape(default=True))


def render_run_html(s: Session, run_id: int, prefix: str = "/artifacts/") -> str:
    run = s.get(Run, run_id)
    if run is None:
        raise LookupError(f"Run {run_id} not found")
    results = [r for r in run.results]
    for r in results:
        r.case  # noqa: B018 - load before render
    passed = sum(r.status == "passed" for r in results)
    return _env.from_string(_TEMPLATE).render(
        run=run, results=results, passed=passed, rate=_rate(passed, len(results)), prefix=prefix
    )
