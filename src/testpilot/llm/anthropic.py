"""Client for Anthropic's native Messages API."""

from __future__ import annotations

from .base import LLMClient, LLMError
from .http import post_json


class AnthropicClient(LLMClient):
    def __init__(self, *, model: str, base_url: str, api_key: str | None = None, **_):
        if not model:
            raise LLMError("No model configured (set llm.model or TESTPILOT_LLM_MODEL).")
        if not api_key:
            raise LLMError("Anthropic API key missing (set ANTHROPIC_API_KEY).")
        self.model = model
        self.url = base_url.rstrip("/") + "/v1/messages"
        self.headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

    def complete(self, system, user, *, json_mode=False, temperature=0.2, max_tokens=4096):
        if json_mode:
            system += "\n\nReply with a single valid JSON value and nothing else."
        payload = {
            "model": self.model,
            "system": system,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": user}],
        }
        data = post_json(self.url, self.headers, payload)
        try:
            return "".join(b.get("text", "") for b in data["content"])
        except (KeyError, TypeError) as exc:
            raise LLMError(f"Unexpected response shape: {str(data)[:200]}") from exc
