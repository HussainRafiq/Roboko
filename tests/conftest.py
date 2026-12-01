"""Test doubles: a scripted LLM and an in-memory fake browser (no Chrome needed)."""

from __future__ import annotations

import json

import pytest

from roboko.browser import Page, StepError
from roboko.browser.locators import build_locators
from roboko.llm import LLMClient


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOKO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ROBOKO_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")


class ScriptedLLM(LLMClient):
    """Returns queued replies in order; records the prompts it saw."""

    def __init__(self, replies=()):
        self.replies = [r if isinstance(r, str) else json.dumps(r) for r in replies]
        self.prompts: list[str] = []
        self.images_seen = 0

    def complete(self, system, user, **kwargs):
        self.prompts.append(user)
        self.images_seen += len(kwargs.get("images") or [])
        if not self.replies:
            raise AssertionError("LLM called more times than scripted")
        return self.replies.pop(0)


LOGIN_SCRIPT = [
    {"action": "type", "index": 0, "text": "{{username}}"},
    {"action": "type", "index": 1, "text": "{{password}}"},
    {"action": "click", "index": 2},
    {"action": "assert_text", "text": "Welcome"},
    {"action": "done", "verdict": "pass", "message": "logged in"},
]


class FakePage(Page):
    """Tiny login app. `button_label` lets tests simulate a UI change that breaks locators."""

    def __init__(self, button_label="Sign in", login_works=True):
        self.login_works = login_works
        self.button_label, self.page, self.typed = button_label, "blank", {}

    def _elements(self):
        if self.page != "login":
            return []
        base = {"type": "", "text": "", "name": "", "id": "", "placeholder": "", "aria": "",
                "testid": "", "href": "", "disabled": False}
        return [
            {**base, "i": 0, "tag": "input", "type": "text", "name": "username"},
            {**base, "i": 1, "tag": "input", "type": "password", "name": "password"},
            {**base, "i": 2, "tag": "button", "text": self.button_label},
        ]

    def _resolve(self, target):
        if target.get("idx") is not None:
            return target["idx"]
        for el in self._elements():
            if any(loc in build_locators(el) for loc in target.get("locators", [])):
                return el["i"]
        raise StepError("Element not found")

    def reset(self):
        self.page, self.typed = "blank", {}

    def goto(self, url):
        self.page = "login"

    def snapshot(self):
        return {"url": f"http://app/{self.page}", "title": self.page, "elements": self._elements(),
                "text": "Welcome back" if self.page == "dash" else "Please sign in"}

    def click(self, target):
        if self._resolve(target) == 2 and self.login_works and self.typed == {"username": "alice", "password": "secret"}:
            self.page = "dash"

    def type_text(self, target, text):
        self.typed[self._elements()[self._resolve(target)]["name"]] = text

    def click_at(self, x, y):
        self.click({"idx": 2})  # any coordinate "hits" the sign-in button

    def select(self, target, option): ...
    def press(self, key): ...
    def visible_text(self):
        return self.snapshot()["text"]

    def current_url(self):
        return self.snapshot()["url"]

    def screenshot(self, path):
        open(path, "wb").write(b"png")

    def close(self): ...
