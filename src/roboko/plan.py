"""Requirement analysis + test planning: scope, targets, entry/exit criteria, test-type strategy.

`default_plan()` works with no LLM. `generate_plan()` lets the LLM tailor it from the documents;
values the user already set always win over generated ones.
"""

from __future__ import annotations

import copy

from .llm import LLMClient, extract_json

DEFAULT_PLAN: dict = {
    "in_scope": [],
    "out_of_scope": [],
    "pages": [""],  # paths audited for accessibility / performance / security / UI
    "browsers": ["chrome"],  # chrome | firefox | edge
    "viewports": ["desktop", "tablet", "mobile"],
    "roles": {},  # role -> {"username": ..., "password": ...} test accounts
    "perf_targets": {"load_ms": 3000, "ttfb_ms": 800, "page_kb": 3000},
    "test_types": {
        "functional": "automated", "ui": "automated", "responsive": "automated",
        "cross_browser": "automated", "accessibility": "automated (axe) + manual review",
        "performance": "automated smoke (navigation timing)", "security": "automated passive checks + manual pentest",
        "exploratory": "manual", "uat": "manual (business sign-off)",
    },
    "entry_criteria": ["Build is deployed to the test environment", "Test environment URL is reachable",
                       "Test accounts exist"],
    "exit_criteria": {
        "min_pass_rate": 95, "min_executed_pct": 100, "all_high_priority_pass": True,
        "max_open_critical": 0, "max_open_major": 0,
        "required_audits": ["accessibility", "performance", "security", "ui"], "require_uat": False,
    },
    "risks": [],
    "lessons": [],  # learned from runs and from your corrections
    "test_prefix": "ROBOKO TEST",  # only records with this title prefix may be deleted
    "cleanup": True,  # delete test records after a data-changing case
    "guide": "",  # standing instructions for the AI tester (workspace to use, things to avoid, ...)
    "check_truncation": True,  # report cut-off text that hovering does not reveal
    "excluded_runs": {},  # run id -> why it is left out of pass rate, trend and sign-off
    "allow_data_changes": False,  # tests that create/edit/delete need this
    "approaches": {"vision_fallback": True, "second_opinion": True},  # escalate to screenshot-based AI when DOM AI is stuck
}

SYSTEM = """You are an SQA lead writing a web test plan from requirement documents.
Reply with JSON using exactly these keys: in_scope[str], out_of_scope[str], pages[str paths like "/login"],
roles[str], risks[str], entry_criteria[str], notes(str).
Only list pages and roles actually evident from the documents."""


def merged_plan(stored: dict | None) -> dict:
    plan = copy.deepcopy(DEFAULT_PLAN)
    for key, value in (stored or {}).items():
        if isinstance(value, dict) and isinstance(plan.get(key), dict):
            plan[key].update(value)
        else:
            plan[key] = value
    return plan


def generate_plan(client: LLMClient, project_name: str, base_url: str, documents: list[str],
                  existing: dict | None = None) -> dict:
    """Return a plan dict: LLM-suggested scope/pages/risks merged under the user's own settings."""
    docs = "\n\n".join(documents)[:12000]
    data = extract_json(client.complete(SYSTEM, f"Application: {project_name} ({base_url})\n\n{docs}",
                                        json_mode=True, max_tokens=1500))
    suggested = {k: data[k] for k in ("in_scope", "out_of_scope", "pages", "risks", "entry_criteria")
                 if isinstance(data.get(k), list) and data[k]}
    suggested["notes"] = str(data.get("notes", ""))
    # user-set values win
    return merged_plan({**suggested, **(existing or {})})


def render_plan_markdown(name: str, base_url: str, plan: dict) -> str:
    ec = plan["exit_criteria"]
    lines = [f"# Test plan: {name}", f"\nEnvironment: {base_url}\n", "## Scope",
             *[f"- In: {x}" for x in plan["in_scope"]], *[f"- Out: {x}" for x in plan["out_of_scope"]],
             "\n## Environments", f"- Browsers: {', '.join(plan['browsers'])}",
             f"- Viewports: {', '.join(plan['viewports'])}",
             f"- Performance targets: {plan['perf_targets']}", "\n## Test types and automation",
             *[f"- {k}: {v}" for k, v in plan["test_types"].items()],
             "\n## Entry criteria", *[f"- {x}" for x in plan["entry_criteria"]],
             "\n## Exit criteria",
             f"- Pass rate >= {ec['min_pass_rate']}% and {ec['min_executed_pct']}% of cases executed",
             f"- All high-priority cases pass: {ec['all_high_priority_pass']}",
             f"- Open critical defects <= {ec['max_open_critical']}, open major <= {ec['max_open_major']}",
             f"- Audits completed: {', '.join(ec['required_audits'])}",
             f"- UAT approval required: {ec['require_uat']}"]
    if plan["risks"]:
        lines += ["\n## Risks", *[f"- {x}" for x in plan["risks"]]]
    return "\n".join(lines)
