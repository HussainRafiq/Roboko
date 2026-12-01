"""LLM abstraction. Everything else in Roboko depends only on `LLMClient`."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod


class LLMError(RuntimeError):
    pass


class LLMClient(ABC):
    @abstractmethod
    def complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = False,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        images: list[bytes] | None = None,
    ) -> str:
        """Reply for one system+user exchange. `images` (PNG bytes) need a vision-capable model."""


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json(text: str):
    """Parse the first JSON object/array in `text`, tolerating fences and chatter."""
    cleaned = _FENCE.sub("", text.strip())
    decoder = json.JSONDecoder()
    for i, ch in enumerate(cleaned):
        if ch in "{[":
            try:
                value, _ = decoder.raw_decode(cleaned[i:])
                return value
            except json.JSONDecodeError:
                continue
    raise LLMError(f"No JSON found in model reply: {text[:200]!r}")
