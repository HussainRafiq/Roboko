"""Routers hand out an `LLMClient` per process role, so each step can use a different model."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable

from .base import LLMClient


class LLMRouter(ABC):
    @abstractmethod
    def for_role(self, role: str) -> LLMClient: ...

    @abstractmethod
    def describe(self) -> dict[str, str]:
        """role -> model id that would be used (for transparency in UI/CLI)."""


class FixedRouter(LLMRouter):
    """One client for every role."""

    def __init__(self, client: LLMClient):
        self.client = client

    def for_role(self, role):
        return self.client

    def describe(self):
        return {r: getattr(self.client, "model", "custom") for r in ("generate", "agent", "analyze")}


class RoleRouter(LLMRouter):
    """Per-role models: explicit overrides win, then 'auto' picking, then the default model."""

    def __init__(
        self,
        make_client: Callable[[str], LLMClient],
        pick_auto: Callable[[str], str],
        default_model: str,
        overrides: dict[str, str] | None = None,
    ):
        self._make, self._pick = make_client, pick_auto
        self._default, self._overrides = default_model, overrides or {}
        self._clients: dict[str, LLMClient] = {}

    def model_for(self, role: str) -> str:
        explicit = self._overrides.get(role)
        if explicit and explicit != "auto":
            return explicit
        if explicit == "auto" or self._default == "auto":
            return self._pick(role)
        return self._default

    def for_role(self, role):
        model = self.model_for(role)
        if model not in self._clients:
            self._clients[model] = self._make(model)
        return self._clients[model]

    def describe(self):
        return {r: self.model_for(r) for r in ("generate", "agent", "analyze")}


def resolve(client_or_router: LLMClient | LLMRouter, role: str) -> LLMClient:
    """Accept either, so callers/tests may pass a plain client."""
    if isinstance(client_or_router, LLMRouter):
        return client_or_router.for_role(role)
    return client_or_router
