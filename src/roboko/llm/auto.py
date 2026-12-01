"""Auto model selection: pick the best-fit model of a provider for each process role.

Roles:
  generate - turning documents into test cases (reasoning-heavy, few calls)  -> strongest model
  agent    - driving the browser step by step (many calls, strict JSON)       -> balanced model
  analyze  - summarising results (simple, cheap)                              -> lightest model

Selection order: explicit per-project `auto_models` > provider's built-in preference
> discovery via the provider's `/models` endpoint ranked by a size/tier heuristic.
"""

from __future__ import annotations

import re

import httpx

from .base import LLMError

ROLES = ("generate", "agent", "analyze", "vision")

# Providers with their own router or a well-known lineup. Edit/extend via `register_auto_models`.
AUTO_MODELS: dict[str, dict[str, str]] = {
    "openrouter": {r: "openrouter/auto" for r in ROLES},  # OpenRouter's native auto-router
    "anthropic": {
        "generate": "claude-opus-5-5",
        "agent": "claude-sonnet-5-5",
        "analyze": "claude-haiku-5-5",
        "vision": "claude-sonnet-5-5",
    },
}

_NOT_CHAT = re.compile(
    r"embed|whisper|tts|speech|audio|image|dall-e|moderation|rerank|transcri|realtime|vision-preview",
    re.I,
)
_STRONG = re.compile(r"opus|pro\b|large|ultra|gpt-5|o[134]\b|405b|reason", re.I)
_FAST = re.compile(r"mini|nano|haiku|flash|small|lite|tiny|instant", re.I)
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*b\b", re.I)


def register_auto_models(provider: str, mapping: dict[str, str]) -> None:
    AUTO_MODELS[provider] = mapping


def _score(model_id: str) -> float:
    if m := _SIZE.search(model_id):
        return float(m.group(1))
    if _FAST.search(model_id):
        return 20
    if _STRONG.search(model_id):
        return 100
    return 50


def rank_models(ids: list[str]) -> list[str]:
    chat = [i for i in ids if not _NOT_CHAT.search(i)]
    return sorted(chat, key=lambda i: (_score(i), i))  # weakest -> strongest, ties by name


def choose(role: str, ranked: list[str]) -> str:
    if not ranked:
        raise LLMError("Provider reported no usable chat models; set `models` explicitly.")
    if role in ("generate", "vision"):
        return ranked[-1]
    if role == "analyze":
        return ranked[0]
    return ranked[len(ranked) // 2]  # agent: middle of the pack


def discover(base_url: str, headers: dict) -> list[str]:
    try:
        resp = httpx.get(base_url.rstrip("/") + "/models", headers=headers, timeout=30)
        resp.raise_for_status()
        return [m["id"] for m in resp.json().get("data", [])]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise LLMError(f"Could not list models for auto-selection: {exc}") from exc
