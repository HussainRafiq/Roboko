"""Provider registry (Open/Closed): add a provider by registering a preset, no edits elsewhere.

To add a provider with a new wire protocol, implement `LLMClient` and register its class
under a new `kind` with `register_kind`.

Project `llm` config keys: provider, model ("auto" = best fit per role), models
({"generate"|"agent"|"analyze": model id or "auto"}), base_url, api_key_env, auto_models.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from .. import config
from . import auto
from .anthropic import AnthropicClient
from .base import LLMClient, LLMError
from .openai_compat import OpenAICompatClient
from .router import FixedRouter, LLMRouter, RoleRouter

_KINDS: dict[str, Callable[..., LLMClient]] = {
    "openai": OpenAICompatClient,
    "anthropic": AnthropicClient,
}

PROVIDERS: dict[str, dict] = {
    "openai": {"kind": "openai", "base_url": "https://api.openai.com/v1", "api_key_env": "OPENAI_API_KEY"},
    "openrouter": {"kind": "openai", "base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY"},
    "anthropic": {"kind": "anthropic", "base_url": "https://api.anthropic.com", "api_key_env": "ANTHROPIC_API_KEY"},
    "ollama": {"kind": "openai", "base_url": "http://localhost:11434/v1"},
    "lmstudio": {"kind": "openai", "base_url": "http://localhost:1234/v1"},
    "azure_foundry": {"kind": "openai", "api_key_env": "AZURE_AI_API_KEY", "auth_header": "api-key"},
    "openai_compatible": {"kind": "openai", "api_key_env": "TESTPILOT_LLM_API_KEY"},
}


def register_kind(kind: str, factory: Callable[..., LLMClient]) -> None:
    _KINDS[kind] = factory


def register_provider(name: str, preset: dict) -> None:
    PROVIDERS[name] = preset


def _resolve(project_llm: dict | None) -> tuple[str, dict, str | None]:
    """Merge global defaults, project overrides and provider preset."""
    cfg = {**config.default_llm_config(), **(project_llm or {})}
    provider = cfg.get("provider", "openai")
    if provider not in PROVIDERS:
        raise LLMError(f"Unknown provider {provider!r}. Known: {', '.join(sorted(PROVIDERS))}")
    preset = {**PROVIDERS[provider], **{k: v for k, v in cfg.items() if v}}
    if not preset.get("base_url"):
        raise LLMError(f"Provider {provider!r} needs a base_url.")
    key_env = preset.get("api_key_env")
    api_key = preset.get("api_key") or (os.environ.get(key_env) if key_env else None)
    return provider, preset, api_key


def _make_client(preset: dict, api_key: str | None, model: str) -> LLMClient:
    kwargs = {"model": model, "base_url": preset["base_url"], "api_key": api_key}
    if preset.get("auth_header"):
        kwargs["auth_header"] = preset["auth_header"]
    if preset.get("extra_headers"):
        kwargs["extra_headers"] = preset["extra_headers"]
    return _KINDS[preset["kind"]](**kwargs)


def build_client(project_llm: dict | None = None) -> LLMClient:
    """A client bound to ONE concrete model. Use `build_router` for 'auto' / per-role models."""
    _, preset, api_key = _resolve(project_llm)
    model = preset.get("model", "")
    if model == "auto":
        raise LLMError("model 'auto' needs build_router(), not build_client().")
    return _make_client(preset, api_key, model)


def build_router(project_llm: dict | None = None) -> LLMRouter:
    """Router giving each process role (generate / agent / analyze) its model."""
    provider, preset, api_key = _resolve(project_llm)
    default = preset.get("model", "")
    overrides = {k: v for k, v in (preset.get("models") or {}).items() if k in auto.ROLES and v}
    if default != "auto" and not overrides:
        return FixedRouter(_make_client(preset, api_key, default))

    table = {**auto.AUTO_MODELS.get(provider, {}), **(preset.get("auto_models") or {})}
    ranked: list[str] = []

    def pick(role: str) -> str:
        nonlocal ranked
        if table.get(role):
            return table[role]
        if not ranked:  # discover once, then reuse for every role
            headers = {}
            if api_key:
                header = preset.get("auth_header", "Authorization")
                headers[header] = f"Bearer {api_key}" if header == "Authorization" else api_key
            ranked = auto.rank_models(auto.discover(preset["base_url"], headers))
        return auto.choose(role, ranked)

    return RoleRouter(lambda m: _make_client(preset, api_key, m), pick, default, overrides)
