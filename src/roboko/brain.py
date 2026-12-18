"""The tester's judgement: think before testing, verify after, and remember what was learned.

design  - what would prove this case, and does running it change data?
judge   - an independent look at the final screen, so one agent's opinion is never the verdict
memory  - routes that worked, reused so later cases do not rediscover the app
dates   - {{today}}-style values, so recordings do not expire next month

State lives in the project's `plan` JSON, so no database migration is needed.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re

from .browser import Page
from .llm import LLMClient, LLMError, extract_json

DESIGN_SYSTEM = """You are a senior manual web tester preparing ONE test case before executing it.
Reply with JSON: {"checks":[str],"changes_data":bool,"reason":str}.
checks: 1-4 concrete, observable things that must be true on screen for this case to PASS. Check the
behaviour itself (which view or item is selected or highlighted, what value is shown), not merely that a
label exists somewhere. Do not require content that is only visible after scrolling, and do not
require records to exist unless the preconditions say there is data. Use {{today}}, {{today_day}}, {{month_year}}, {{week_range}} instead of literal current dates.
changes_data: true if executing it creates, edits, deletes, sends, books, approves, pays or otherwise
changes anything stored by the application (signing in and navigating do not count). If unsure, true."""

JUDGE_SYSTEM = """You are a strict, independent test reviewer. You did not run the test. Judge from the
screenshot and page text of the final state, plus any machine-verified text checks listed. Reply with JSON:
{"verdict":"pass"|"fail"|"unclear","evidence":str}.
Content scrolled out of view is not a violation. An empty-state message ("nothing planned", "no results")
is correct behaviour when there is no data, unless the case requires data.
pass: every check is visibly satisfied. fail: the application visibly violates a check.
unclear: the evidence does not show it either way, or the test appears to be on the wrong screen,
still loading, or blocked by a popup. Never give the benefit of the doubt."""

MEMORY_ROUTES = 6

# English names, not locale strftime, so a recorded check matches the page text
# on any machine. Short names are the week-heading form ("30 Nov").
_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_MONTHS_SHORT = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
# Longest first. Otherwise "December 2026" eats the tail of "2 December 2026",
# and on Sunday "6 Dec 2026" eats the tail of "30 Nov – 6 Dec 2026".
# year and today_day stay out: "2026" and "2" would rewrite unrelated numbers.
_TEMPLATE_KEYS = (
    "week_range",
    "week_range_em",
    "week_range_hyphen",
    "today_long",
    "tomorrow_long",
    "today_us",
    "tomorrow_us",
    "today_medium",
    "tomorrow_medium",
    "month_year",
    "today",
    "tomorrow",
)
_DAY_PREFIX = re.compile(r"(?:^|[^A-Za-z0-9])(?:[1-9]|[12]\d|3[01]) $")


def _day_month(when: dt.datetime, *, full: bool) -> str:
    month = (_MONTHS if full else _MONTHS_SHORT)[when.month - 1]
    return f"{when.day} {month} {when.year}"


def _month_day(when: dt.datetime) -> str:
    return f"{_MONTHS[when.month - 1]} {when.day}, {when.year}"


def _week_bounds(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    start = (now - dt.timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return start, start + dt.timedelta(days=6)


def _week_range(start: dt.datetime, end: dt.datetime, sep: str = " – ") -> str:
    """Monday through Sunday. The month is named on both sides, including same-month weeks.
    A year change puts the year on the left date too."""
    left = _MONTHS_SHORT[start.month - 1]
    right = _MONTHS_SHORT[end.month - 1]
    if start.year != end.year:
        return f"{start.day} {left} {start.year}{sep}{end.day} {right} {end.year}"
    return f"{start.day} {left}{sep}{end.day} {right} {end.year}"


def _replace_whole(text: str, value: str, token: str, *, skip_day_prefix: bool = False) -> str:
    """Replace whole date tokens only, so single-digit days do not rewrite 12 or 22."""
    pattern = rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])"

    def _sub(match: re.Match[str]) -> str:
        if skip_day_prefix and _DAY_PREFIX.search(text[:match.start()]):
            return match.group(0)
        return token

    return re.sub(pattern, _sub, text)


def _swap_dates(text: str, values: dict[str, str]) -> str:
    for key in _TEMPLATE_KEYS:
        value = values.get(key) or ""
        if not value:
            continue
        text = _replace_whole(text, value, "{{" + key + "}}", skip_day_prefix=key == "month_year")
    return text


def builtin_values(now: dt.datetime | None = None) -> dict[str, str]:
    now = now or dt.datetime.now()
    tomorrow = now + dt.timedelta(days=1)
    week_start, week_end = _week_bounds(now)
    return {
        "today": now.strftime("%Y-%m-%d"),
        "today_day": str(now.day),
        "tomorrow": tomorrow.strftime("%Y-%m-%d"),
        "month_year": f"{_MONTHS[now.month - 1]} {now.year}",
        "year": str(now.year),
        "week_range": _week_range(week_start, week_end),
        "week_range_hyphen": _week_range(week_start, week_end, " - "),
        "week_range_em": _week_range(week_start, week_end, " — "),
        "today_long": _day_month(now, full=True),
        "today_medium": _day_month(now, full=False),
        "today_us": _month_day(now),
        "tomorrow_long": _day_month(tomorrow, full=True),
        "tomorrow_medium": _day_month(tomorrow, full=False),
        "tomorrow_us": _month_day(tomorrow),
    }


def templatize(recording: dict, values: dict[str, str] | None = None) -> dict:
    """Swap literal current dates in recorded assertions for placeholders."""
    values = values or builtin_values()
    steps = []
    for step in recording["steps"]:
        if step["action"].startswith("assert") and step.get("text"):
            step = {**step, "text": _swap_dates(step["text"], values)}
        steps.append(step)
    return {**recording, "steps": steps}


def _fingerprint(case: dict) -> str:
    body = json.dumps([case.get(k) for k in ("title", "steps", "expected", "preconditions", "guide")])
    return hashlib.sha1(body.encode()).hexdigest()[:12]


def design_case(client: LLMClient, case: dict, cache: dict) -> dict | None:
    """Cached per case content. Returns None if the model could not produce a usable design."""
    key = _fingerprint(case)
    if key in cache:
        return cache[key]
    prompt = json.dumps({k: case.get(k) for k in
                         ("title", "description", "preconditions", "steps", "expected", "test_type", "guide")})
    try:
        data = extract_json(client.complete(DESIGN_SYSTEM, prompt, json_mode=True, max_tokens=1500))
        checks = [str(c) for c in data["checks"] if str(c).strip()]
        design = {"checks": checks[:4], "changes_data": data.get("changes_data") is not False,
                  "reason": str(data.get("reason", ""))}
    except (LLMError, KeyError, TypeError, AttributeError):
        return None
    cache[key] = design
    return design


def judge(client: LLMClient, page: Page, case: dict, checks: list[str],
          facts: list[str] | None = None) -> tuple[str, str]:
    """('pass'|'fail'|'unclear', evidence) about the page as it is now."""
    try:
        text = " ".join(page.visible_text().split())[:3000]
        prompt = (f"Project guide: {case.get('guide') or '(none)'}\nTest case: {case['title']}\nExpected: {case.get('expected', '')}\nChecks:\n"
                  + "\n".join(f"- {c}" for c in checks) + f"\n\nVisible page text:\n{text}")
        if facts:
            prompt += ("\n\nExact-text checks that passed earlier in this run (machine verified, may no "
                       "longer be on screen):\n" + "\n".join(f"- {f}" for f in facts))
        reply = client.complete(JUDGE_SYSTEM, prompt, json_mode=True, max_tokens=1500,
                                images=[page.screenshot_png()])
        data = extract_json(reply)
        verdict = str(data.get("verdict", "unclear")).lower()
        return (verdict if verdict in ("pass", "fail") else "unclear"), str(data.get("evidence", ""))[:400]
    except Exception as exc:  # a reviewer that cannot look must not decide
        return "unclear", f"Reviewer unavailable: {type(exc).__name__}"


def routes(plan: dict) -> list[str]:
    """What worked before, newest last: handed to the agent as app knowledge."""
    return [f"{title}: {' > '.join(steps)}" for title, steps in
            list((plan.get("memory") or {}).items())[-MEMORY_ROUTES:]]


def remember(memory: dict, title: str, step_descriptions: list[str]) -> dict:
    memory = {k: v for k, v in memory.items() if k != title}
    memory[title] = step_descriptions[:15]
    return dict(list(memory.items())[-20:])
