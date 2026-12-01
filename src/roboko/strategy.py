"""Which approach, and when? Two layers:

1. Design time: the generator (LLM) tags each case `ui` or `api` with a reason; imported BDD/keyword
   cases are `keyword` when every step is a known keyword.
2. Run time: an escalation ladder. Cheap and deterministic first, smarter and costlier only when the
   cheaper approach cannot proceed (a *test issue*). A genuine product failure ends the ladder.

    replay (+ local self-heal)  ->  agent_dom  ->  agent_vision (-> coordinate click)
"""

from __future__ import annotations

MODES = ("auto", "explore", "replay")


def ladder(case: dict, *, mode: str = "auto", heal: bool = True, has_recording: bool = False,
           vision_fallback: bool = True) -> list[str]:
    if case.get("approach") == "api" or case.get("api_spec"):
        return ["api"]
    if mode == "replay":
        return ["replay"] if has_recording else []
    steps: list[str] = []
    if case.get("keywords") and mode == "auto":
        steps.append("keyword")
    elif has_recording and mode == "auto":
        steps.append("replay")
    if not steps or heal:
        steps.append("agent_dom")
        if vision_fallback:
            steps.append("agent_vision")
    return steps


def normalize_generated(item: dict) -> dict:
    """Validate the LLM's approach choice; fall back to `ui` rather than trust a broken API spec."""
    approach = str(item.get("approach", "ui")).lower()
    spec = item.get("api_spec") if isinstance(item.get("api_spec"), dict) else None
    if approach == "api" and not (spec and isinstance(spec.get("requests"), list) and spec["requests"]):
        approach, spec = "ui", None
    if approach != "api":
        approach, spec = "ui", None
    rows = [r for r in (item.get("data_sets") or []) if isinstance(r, dict)]
    return {"approach": approach, "approach_reason": str(item.get("approach_reason", "")),
            "api_spec": spec, "data_sets": [{str(k): str(v) for k, v in r.items()} for r in rows]}


def explain(case: dict, has_recording: bool = False) -> str:
    plan = " -> ".join(ladder(case, has_recording=has_recording)) or "(nothing runnable)"
    rows = f", data-driven x{len(case['data_sets'])}" if case.get("data_sets") else ""
    why = f" Reason: {case['approach_reason']}" if case.get("approach_reason") else ""
    return f"{plan}{rows}.{why}"
