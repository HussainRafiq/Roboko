"""Where a case's recordings live: one per data row, so each row replays its own checks.

Stored shape: {"version", "steps", "row"?, "rows"?: {row key: recording}}. The top level is the most
recent recording and serves rows that have none yet (the replay guards still apply to those).
"""

from __future__ import annotations

import json


def row_key(row: dict) -> str:
    return json.dumps(row, sort_keys=True, ensure_ascii=False)


def compact(steps: list[dict]) -> list[dict]:
    """Merge runs of "wait" steps: the agent often waits many times in a row for one slow screen."""
    out: list[dict] = []
    for step in steps:
        if not (step.get("action") == "wait" and out and out[-1].get("action") == "wait"):
            out.append(step)
    return out


def recording_for(stored: dict | None, row: dict) -> dict | None:
    if not stored:
        return None
    return (stored.get("rows") or {}).get(row_key(row)) or {k: v for k, v in stored.items() if k != "rows"}


def store(stored: dict | None, row: dict, new: dict) -> dict:
    latest = {k: v for k, v in new.items() if k != "rows"}
    latest["steps"] = compact(latest.get("steps", []))
    if not row:
        return latest
    latest["row"] = row
    rows = dict((stored or {}).get("rows") or {})
    rows[row_key(row)] = latest
    return {**latest, "rows": rows}
