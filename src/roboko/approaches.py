"""Testing approaches as plug-ins (Open/Closed). Each one turns a `CaseContext` into an `Outcome`.

Built in: replay (recorded script + local self-heal), keyword (readable scripts), agent_dom (AI over the
accessibility-style snapshot), agent_vision (AI with screenshot, coordinate click as last resort),
api (backend calls, no UI). Add one with `@register_approach`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field

from .agent import Outcome, explore
from .api_runner import run_api_spec
from .browser import Page
from .keywords import KeywordError, parse_keywords
from .llm import LLMClient, LLMError
from .recording import StepRecorder
from .replay import replay


@dataclass
class CaseContext:
    page: Page
    case: dict
    base_url: str
    credentials: dict  # secrets: names shown to the LLM, values never
    data: dict  # data-driven row (non-secret values)
    recording: dict | None
    new_recorder: Callable[[], StepRecorder]
    get_client: Callable[[str], LLMClient]  # role -> client
    max_steps: int = 25
    options: dict = field(default_factory=dict)


class Approach(ABC):
    name: str = ""
    description: str = ""

    @abstractmethod
    def run(self, ctx: CaseContext) -> Outcome: ...


APPROACHES: dict[str, Approach] = {}


def register_approach(cls):
    inst = cls()
    APPROACHES[inst.name] = inst
    return cls


def _error(message: str) -> Outcome:
    return Outcome("error", message, failure_type="test_issue")


@register_approach
class ReplayApproach(Approach):
    name = "replay"
    description = "Replay the recorded script; heal broken locators locally by role and name."

    def run(self, ctx):
        if not ctx.recording:
            return _error("No recording to replay yet.")
        return replay(ctx.page, ctx.recording, base_url=ctx.base_url, credentials=ctx.credentials,
                      recorder=ctx.new_recorder(), data=ctx.data)


@register_approach
class KeywordApproach(Approach):
    name = "keyword"
    description = "Run a human-readable keyword/Gherkin script deterministically (no AI)."

    def run(self, ctx):
        try:
            recording = parse_keywords(ctx.case.get("keywords", ""))
        except KeywordError as exc:
            return _error(str(exc))
        out = replay(ctx.page, recording, base_url=ctx.base_url, credentials=ctx.credentials,
                     recorder=ctx.new_recorder(), data=ctx.data)
        out.recording = None  # the keyword script itself is the source of truth
        return out


class _AgentApproach(Approach):
    vision = False
    role = "agent"

    def run(self, ctx):
        try:
            client = ctx.get_client(self.role)
            return explore(ctx.page, client, ctx.case, base_url=ctx.base_url, credentials=ctx.credentials,
                           recorder=ctx.new_recorder(), max_steps=ctx.max_steps, data=ctx.data,
                           vision=self.vision)
        except LLMError as exc:  # misconfigured provider/model/key, or model without vision
            return _error(f"LLM error: {exc}")


@register_approach
class AgentDomApproach(_AgentApproach):
    name = "agent_dom"
    description = "AI agent reads roles/names from the page and decides each step; the run is recorded."


@register_approach
class AgentVisionApproach(_AgentApproach):
    name = "agent_vision"
    description = "AI agent also sees a screenshot; may click coordinates as a last resort."
    vision = True
    role = "vision"


@register_approach
class ApiApproach(Approach):
    name = "api"
    description = "Call the backend directly and assert status codes and JSON; skips the browser."

    def run(self, ctx):
        spec = ctx.case.get("api_spec") or {}
        if not spec.get("requests"):
            return _error("API test has no requests.")
        return run_api_spec(spec, base_url=ctx.base_url, values={**ctx.credentials, **ctx.data},
                            recorder=ctx.new_recorder())
