import io

import pytest

from conftest import ScriptedLLM
from roboko.browser.locators import build_locators
from roboko.executor import substitute
from roboko.generator import generate_cases
from roboko.ingest import extract_text
from roboko.llm import LLMError, extract_json


def test_extract_json_handles_fences_and_chatter():
    assert extract_json('Sure!\n```json\n{"a": [1, 2]}\n```') == {"a": [1, 2]}
    with pytest.raises(LLMError):
        extract_json("no json here")


def test_parsers_text_csv_xlsx_docx():
    assert extract_text("a.md", b"# hi") == "# hi"
    assert "a | b" in extract_text("a.csv", b"a,b\n1,2")
    from openpyxl import Workbook

    wb, buf = Workbook(), io.BytesIO()
    wb.active.append(["Login", "works"])
    wb.save(buf)
    assert "Login | works" in extract_text("u.xlsx", buf.getvalue())
    from docx import Document

    doc, buf = Document(), io.BytesIO()
    doc.add_paragraph("User can reset password")
    doc.save(buf)
    assert "reset password" in extract_text("u.docx", buf.getvalue())
    with pytest.raises(ValueError):
        extract_text("x.exe", b"")


def test_locators_prefer_stable_attributes_and_skip_dynamic_ids():
    el = {"tag": "button", "id": "btn-123456", "name": "go", "text": 'Say "hi"', "testid": "go-btn"}
    locs = build_locators(el)
    assert locs[0] == {"by": "css", "value": '[data-testid="go-btn"]'}
    assert all("btn-123456" not in loc.get("value", "") for loc in locs)
    assert {"by": "role", "role": "button", "name": 'Say "hi"'} in locs
    assert locs[-1]["by"] == "xpath"


def test_substitute_only_known_placeholders():
    assert substitute("{{username}}/{{nope}}", {"username": "bob"}) == "bob/{{nope}}"


def test_generator_dedupes_and_caps():
    reply = {"test_cases": [{"title": "Login", "steps": ["a"]}, {"title": "login"}, {"title": "Logout"}]}
    cases = generate_cases(ScriptedLLM([reply]), ["doc"], max_cases=5)
    assert [c.title for c in cases] == ["Login", "Logout"]


def test_auto_ranking_and_choice():
    from roboko.llm.auto import choose, rank_models

    ranked = rank_models(["text-embedding-3", "m-mini", "m-base", "m-pro", "whisper-1"])
    assert ranked == ["m-mini", "m-base", "m-pro"]  # non-chat dropped, weak -> strong
    assert (choose("generate", ranked), choose("agent", ranked), choose("analyze", ranked)) == (
        "m-pro", "m-base", "m-mini")
    assert rank_models(["llama-8b", "llama-70b"]) == ["llama-8b", "llama-70b"]


def test_router_fixed_auto_and_per_role_overrides(monkeypatch):
    from roboko.llm import build_router
    from roboko.llm.auto import register_auto_models

    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    fixed = build_router({"provider": "openrouter", "model": "vendor/m1"})
    assert set(fixed.describe().values()) == {"vendor/m1"}

    auto = build_router({"provider": "openrouter", "model": "auto"})
    assert set(auto.describe().values()) == {"openrouter/auto"}

    register_auto_models("anthropic", {"generate": "g", "agent": "a", "analyze": "n", "vision": "v"})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    anth = build_router({"provider": "anthropic", "model": "auto", "models": {"agent": "custom-x"}})
    assert anth.describe() == {"generate": "g", "agent": "custom-x", "analyze": "n", "vision": "v"}
    assert anth.for_role("agent").model == "custom-x"


def test_flutter_and_react_generated_ids_are_never_used_as_locators():
    for ident in ("flt-semantic-node-13", ":r1a:"):
        el = {"tag": "flt-semantics", "id": ident, "role": "button", "label": "Apps"}
        assert build_locators(el) == [{"by": "role", "role": "button", "name": "Apps"}]
