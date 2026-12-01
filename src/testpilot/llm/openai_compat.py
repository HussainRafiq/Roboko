"""Client for any OpenAI-compatible chat API: OpenAI, OpenRouter, Ollama, LM Studio,
vLLM, Azure AI Foundry, LiteLLM proxies, ..."""

from __future__ import annotations

from .base import LLMClient, LLMError
from .http import post_json


class OpenAICompatClient(LLMClient):
    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        api_key: str | None = None,
        auth_header: str = "Authorization",
        extra_headers: dict | None = None,
    ):
        if not model:
            raise LLMError("No model configured (set llm.model or TESTPILOT_LLM_MODEL).")
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.headers = {"Content-Type": "application/json", **(extra_headers or {})}
        if api_key:
            self.headers[auth_header] = (
                f"Bearer {api_key}" if auth_header == "Authorization" else api_key
            )

    def complete(self, system, user, *, json_mode=False, temperature=0.2, max_tokens=4096):
        payload = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            data = post_json(self.url, self.headers, payload)
        except LLMError:
            if not json_mode:
                raise
            # Some local servers reject response_format; retry without it.
            payload.pop("response_format")
            data = post_json(self.url, self.headers, payload)
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected response shape: {str(data)[:200]}") from exc
