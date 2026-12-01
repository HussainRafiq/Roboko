"""Shared HTTP helper with retry/backoff for provider clients."""

from __future__ import annotations

import time

import httpx

from .base import LLMError

RETRY_STATUSES = {429, 500, 502, 503, 504}


def post_json(url: str, headers: dict, payload: dict, *, timeout: float = 120, retries: int = 3):
    last = ""
    for attempt in range(retries):
        try:
            resp = httpx.post(url, headers=headers, json=payload, timeout=timeout)
        except httpx.HTTPError as exc:
            last = str(exc)
        else:
            if resp.status_code < 400:
                return resp.json()
            last = f"HTTP {resp.status_code}: {resp.text[:300]}"
            if resp.status_code not in RETRY_STATUSES:
                raise LLMError(last)
        time.sleep(2**attempt)
    raise LLMError(f"LLM request failed after {retries} attempts: {last}")
