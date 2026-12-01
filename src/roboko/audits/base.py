"""Audit framework: non-functional web checks (accessibility, performance, security, UI).

Add a check by subclassing `Check` and decorating it with `@register_check`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..browser import BrowserInspector, Page

SEVERITIES = ("critical", "major", "minor", "trivial")


@dataclass
class Finding:
    category: str  # accessibility | performance | security | ui
    rule: str
    severity: str
    url: str
    message: str
    evidence: str = ""

    @property
    def fingerprint(self) -> str:
        return f"audit:{self.category}:{self.rule}:{self.url}"


@dataclass
class AuditContext:
    page: Page
    inspector: BrowserInspector
    url: str
    viewport: str  # e.g. "desktop"
    targets: dict = field(default_factory=dict)  # perf targets etc. from the project plan


class Check(ABC):
    category: str = ""
    per_viewport: bool = False  # run at every viewport, or only the first

    @abstractmethod
    def run(self, ctx: AuditContext) -> list[Finding]: ...


CHECKS: list[Check] = []


def register_check(cls):
    CHECKS.append(cls())
    return cls
