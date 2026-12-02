"""Client for any OpenAI-compatible chat API: OpenAI, OpenRouter, Ollama, LM Studio,
vLLM, Azure AI Foundry, LiteLLM proxies, ..."""

from __future__ import annotations

import base64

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
            raise LLMError("No model configured (set llm.model or ROBOKO_LLM_MODEL).")
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.headers = {"Content-Type": "application/json", **(extra_headers or {})}
        if api_key:
            self.headers[auth_header] = (
                f"Bearer {api_key}" if auth_header == "Authorization" else api_key
            )

    @staticmethod
    def _content(user: str, images):
        if not images:
            return user
        parts = [{"type": "text", "text": user}]
        for png in images:
            url = "data:image/png;base64," + base64.b64encode(png).decode()
            parts.append({"type": "image_url", "image_url": {"url": url}})
        return parts

    def complete(self, system, user, *, json_mode=False, temperature=0.2, max_tokens=4096, images=None):
        payload = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": self._content(user, images)},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = self._post(payload, json_mode)
        text, reason = self._text(data)
        if not text.strip():
            # Reasoning models can spend the whole budget thinking and return nothing: give them room once.
            payload["max_tokens"] = min(max_tokens * 4, 16000)
            data = self._post(payload, json_mode)
            text, reason = self._text(data)
        if not text.strip():
            raise LLMError(f"Model {self.model} returned an empty reply (finish_reason={reason}). "
                           "Pick a different model for this step.")
        return text

    def _post(self, payload: dict, json_mode: bool) -> dict:
        try:
            return post_json(self.url, self.headers, payload)
        except LLMError:
            if not json_mode or "response_format" not in payload:
                raise
            payload.pop("response_format")  # some local servers reject response_format
            return post_json(self.url, self.headers, payload)

    @staticmethod
    def _text(data: dict) -> tuple[str, str]:
        try:
            choice = data["choices"][0]
            return choice["message"].get("content") or "", str(choice.get("finish_reason"))
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError(f"Unexpected response shape: {str(data)[:200]}") from exc
