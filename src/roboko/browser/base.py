"""Browser abstraction. The agent/replayer depend only on `Page`, so a contributor can add
a Playwright (or any other) backend by implementing this interface."""

from __future__ import annotations

import os
import tempfile
from abc import ABC, abstractmethod


class StepError(RuntimeError):
    """A browser step could not be performed."""


class AssertionFailed(StepError):
    """An assertion step did not hold: the test case fails."""


class Page(ABC):
    """Target = {"idx": int | None, "locators": [{"by": "css"|"xpath"|"role", ...}]}."""

    @abstractmethod
    def reset(self) -> None: ...

    @abstractmethod
    def goto(self, url: str) -> None: ...

    @abstractmethod
    def snapshot(self) -> dict:
        """{"url","title","text","elements":[{i,tag,type,role,label,text,name,id,placeholder,aria,testid,href}]}"""

    @abstractmethod
    def click(self, target: dict) -> None: ...

    @abstractmethod
    def type_text(self, target: dict, text: str) -> None: ...

    @abstractmethod
    def select(self, target: dict, option: str) -> None: ...

    @abstractmethod
    def press(self, key: str) -> None: ...

    @abstractmethod
    def visible_text(self) -> str: ...

    @abstractmethod
    def current_url(self) -> str: ...

    @abstractmethod
    def screenshot(self, path: str) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    # ---- optional capabilities (defaults keep minimal backends working)
    def click_at(self, x: int, y: int) -> None:
        """Coordinate click: a last resort for canvas/unlabelled UIs. Fragile by nature."""
        raise StepError("This browser backend does not support coordinate clicks.")

    def wait_until_stable(self) -> None:
        """Return once the screen has stopped changing (backends without a notion of it do nothing)."""
        return None

    def hover_at(self, x: int, y: int) -> None:
        """Move the pointer there (to reveal tooltips)."""
        raise StepError("This browser backend does not support hovering.")

    def screenshot_png(self) -> bytes:
        """PNG bytes of the viewport (used by the vision approach)."""
        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            self.screenshot(path)
            with open(path, "rb") as fh:
                return fh.read()
        finally:
            os.remove(path)


class BrowserInspector(ABC):
    """Optional capabilities audits need. A `Page` backend may implement this as well."""

    @abstractmethod
    def evaluate(self, script: str, *args): ...

    @abstractmethod
    def set_viewport(self, width: int, height: int) -> None: ...

    @abstractmethod
    def cookies(self) -> list[dict]: ...

    @abstractmethod
    def console_errors(self) -> list[str]: ...

    @abstractmethod
    def run_axe(self) -> list[dict]:
        """Accessibility violations: [{id, impact, help, helpUrl, nodes}]"""
