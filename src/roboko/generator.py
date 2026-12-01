"""Turn use-case documents into structured test cases using an LLM."""

from __future__ import annotations

from dataclasses import dataclass, field

from .llm import LLMClient, extract_json

SYSTEM = """You are a senior QA engineer. From the use-case documents, design end-to-end \
browser test cases for a web application.
Reply with JSON: {"test_cases":[{"title":str,"description":str,"priority":"high|medium|low",\
"steps":[str],"expected":str}]}.
Rules: steps are concrete user actions in plain English; expected is an observable outcome \
(text or URL change); never put real secrets in steps - refer to logins as {{username}} / {{password}} \
placeholders; cover happy paths and key negative paths; no duplicates."""

CHUNK_CHARS = 12_000


@dataclass
class GeneratedCase:
    title: str
    description: str = ""
    priority: str = "medium"
    steps: list[str] = field(default_factory=list)
    expected: str = ""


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
                )
            )
    return cases[:max_cases]
