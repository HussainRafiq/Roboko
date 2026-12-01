"""Turn use-case documents into structured test cases using an LLM."""

from __future__ import annotations

from dataclasses import dataclass, field

from .llm import LLMClient, extract_json

SYSTEM = """You are a senior QA engineer / SQA analyst designing WEB application tests from requirements.
Apply real test-design techniques: equivalence partitioning, boundary value analysis, negative and error-guessing tests, state/flow coverage, input validation, basic security checks (e.g. protected pages need login, no raw error leaks) and basic usability. Prioritise by business risk.
Reply with JSON: {"test_cases":[{"title":str,"description":str,"test_type":"smoke|functional|negative|boundary|validation|security|usability|regression","priority":"high|medium|low","requirement_ref":str,"preconditions":[str],"test_data":{str:str},"steps":[str],"expected":str}]}.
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
                )
            )
    return cases[:max_cases]
