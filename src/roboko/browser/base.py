"""Browser abstraction. The agent/replayer depend only on `Page`, so a contributor can add
a Playwright (or any other) backend by implementing this interface."""

from __future__ import annotations

from abc import ABC, abstractmethod


class StepError(RuntimeError):
    """A browser step could not be performed."""


class AssertionFailed(StepError):
    """An assertion step did not hold: the test case fails."""


class Page(ABC):
    """Target = {"idx": int | None, "locators": [{"by": "css"|"xpath", "value": str}]}."""

    @abstractmethod
    def reset(self) -> None: ...

    @abstractmethod
    def goto(self, url: str) -> None: ...

    @abstractmethod
    def snapshot(self) -> dict:
        """{"url","title","text","elements":[{i,tag,type,text,name,id,placeholder,aria,testid,href}]}"""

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
