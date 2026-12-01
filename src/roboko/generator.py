"""Turn use-case documents into structured test cases using an LLM."""

from __future__ import annotations

from dataclasses import dataclass, field

from .llm import LLMClient, extract_json
from .strategy import normalize_generated

SYSTEM = """You are a senior QA engineer / SQA analyst designing WEB application tests from requirements.
Apply real test-design techniques: equivalence partitioning, boundary value analysis, negative and error-guessing tests, state/flow coverage, input validation, basic security checks (e.g. protected pages need login, no raw error leaks) and basic usability. Prioritise by business risk.
Reply with JSON: {"test_cases":[{"title":str,"description":str,"test_type":"smoke|functional|negative|boundary|validation|security|usability|regression","priority":"high|medium|low","requirement_ref":str,"preconditions":[str],"test_data":{str:str},"steps":[str],"expected":str,"approach":"ui|api","approach_reason":str,"api_spec":{"requests":[{"name":str,"method":str,"url":str,"headers":{},"json":{},"expect_status":int,"expect_json":{"dotted.path":value},"expect_contains":str,"save":{"var":"dotted.path"}}]},"data_sets":[{str:str}]}]}.
CHOOSE THE APPROACH PER CASE and explain it in approach_reason:
- "api" ONLY when the documents name concrete endpoints and the goal is backend logic, status codes or data
  validation that needs no rendering; then fill api_spec (omit it otherwise).
- "ui" for anything a user sees or does in the browser (default).
- Use data_sets (list of value rows) when the SAME flow must run with several inputs (invalid emails, boundary
  lengths, roles); refer to the values as {{key}} in steps/expected instead of writing many near-duplicate cases.
Rules: requirement_ref is the requirement/use-case id or short name this case verifies; steps are concrete user actions in plain English; expected is one observable outcome (visible text or URL change); never put real secrets anywhere - use {{username}} / {{password}} placeholders; one purpose per test; include happy path AND negative/boundary cases; no duplicates; keep tests independent."""

CHUNK_CHARS = 12_000


@dataclass
class GeneratedCase:
    title: str
    description: str = ""
    priority: str = "medium"
    steps: list[str] = field(default_factory=list)
    expected: str = ""
    test_type: str = "functional"
    requirement_ref: str = ""
    preconditions: list[str] = field(default_factory=list)
    test_data: dict = field(default_factory=dict)
    approach: str = "ui"
    approach_reason: str = ""
    api_spec: dict | None = None
    data_sets: list = field(default_factory=list)


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    chunks, current = [], ""
    for para in text.split("\n"):
        if len(current) + len(para) > size and current:
            chunks.append(current)
            current = ""
        current += para + "\n"
    if current.strip():
        chunks.append(current)
    return chunks


def generate_cases(
    client: LLMClient,
    documents: list[str],
    *,
    app_context: str = "",
    max_cases: int = 20,
) -> list[GeneratedCase]:
    seen: set[str] = set()
    cases: list[GeneratedCase] = []
    for chunk in (c for doc in documents for c in chunk_text(doc)):
        if len(cases) >= max_cases:
            break
        user = f"Application: {app_context}\nGenerate up to {max_cases - len(cases)} test cases.\n\n{chunk}"
        data = extract_json(client.complete(SYSTEM, user, json_mode=True, max_tokens=4096))
        items = data.get("test_cases", []) if isinstance(data, dict) else data
        for item in items:
            title = str(item.get("title", "")).strip()
            if not title or title.lower() in seen:
                continue
            seen.add(title.lower())
            cases.append(
                GeneratedCase(
                    title=title,
                    description=str(item.get("description", "")),
                    priority=str(item.get("priority", "medium")).lower(),
                    steps=[str(s) for s in item.get("steps", [])],
                    expected=str(item.get("expected", "")),
                    test_type=str(item.get("test_type", "functional")).lower(),
                    requirement_ref=str(item.get("requirement_ref", "")),
                    preconditions=[str(p) for p in item.get("preconditions", [])],
                    test_data={str(k): str(v) for k, v in (item.get("test_data") or {}).items()},
                    **normalize_generated(item),
                )
            )
    return cases[:max_cases]
