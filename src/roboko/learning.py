"""Self-learning from experience (not model training): lessons per project.

reflect  - after an AI-driven run, write down what would help next time
relevant - pick the lessons that fit the case about to run
reward   - lessons present in a passing run gain score, in a failing one lose it; useless ones drop out
correct  - a person's correction outranks everything and is never pruned

Lessons live in the project's plan JSON. Nothing is shared between projects.
"""

from __future__ import annotations

import json
import re

from .llm import LLMClient, extract_json

MAX_LESSONS = 60
IN_PROMPT = 8
DROP_BELOW = -2

REFLECT_SYSTEM = """You are a web tester reviewing your own run so the next run goes better.
Reply with JSON: {"lessons":[str]} with at most 3 short, reusable lessons about THIS application or this kind of
test (where things are, what to wait for, what not to do, what really proves success). No generic testing advice,
no one-off values such as dates, no personal names, e-mail addresses or secrets. Never suggest a weaker or\nsubstitute check than the test case asks for. Do not restate a lesson already given. Empty list if nothing is new."""

_PRIVATE = re.compile(r"[\w.+-]+@[\w-]+\.\w+|https?://\S{60,}")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower())}


def add(lessons: list[dict], texts: list[str], *, case: str = "", source: str = "run") -> list[dict]:
    out = list(lessons)
    known = {item["text"].lower() for item in out}
    for raw in texts:
        text = _PRIVATE.sub("[removed]", str(raw)).strip()[:240]
        if len(text) > 8 and text.lower() not in known:
            known.add(text.lower())
            out.append({"text": text, "case": case, "source": source, "score": 0})
    people = [x for x in out if x["source"] == "human"]
    learned = [x for x in out if x["source"] != "human"]
    return people + learned[-max(MAX_LESSONS - len(people), 0):]


def relevant(lessons: list[dict], case: dict, limit: int = IN_PROMPT) -> list[str]:
    wanted = _words(f"{case.get('title', '')} {' '.join(case.get('steps') or [])} {case.get('expected', '')}")

    def rank(item):
        overlap = len(wanted & _words(item["text"] + " " + item.get("case", "")))
        return (item["source"] == "human", item.get("case") == case.get("title"), overlap + item["score"])

    chosen = [x for x in sorted(lessons, key=rank, reverse=True) if rank(x) > (False, False, 0)]
    return [x["text"] for x in chosen[:limit]]


def reward(lessons: list[dict], used: list[str], passed: bool) -> list[dict]:
    out = []
    for item in lessons:
        if item["text"] in used:
            item = {**item, "score": max(-3, min(5, item["score"] + (1 if passed else -1)))}
        if item["source"] == "human" or item["score"] > DROP_BELOW:
            out.append(item)
    return out


def reflect(client: LLMClient, case: dict, status: str, message: str, logs: list) -> list[str]:
    """Best effort: learning must never break a run."""
    try:
        trail = [f"{log.status}: {log.description}" + (f" ({log.error[:80]})" if log.error else "")
                 for log in logs][-30:]
        prompt = json.dumps({"case": case.get("title"), "expected": case.get("expected"),
                             "verdict": status, "why": message[:500], "steps": trail})
        data = extract_json(client.complete(REFLECT_SYSTEM, prompt, json_mode=True, max_tokens=1200))
        return [str(x) for x in data["lessons"]][:3]
    except Exception:
        return []
