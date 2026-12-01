"""Document parsers. Add a format by decorating a function with `@register_parser(".ext")`."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable
from pathlib import Path

Parser = Callable[[bytes], str]
_PARSERS: dict[str, Parser] = {}


def register_parser(*extensions: str) -> Callable[[Parser], Parser]:
    def deco(fn: Parser) -> Parser:
        for ext in extensions:
            _PARSERS[ext.lower()] = fn
        return fn

    return deco


def supported_extensions() -> list[str]:
    return sorted(_PARSERS)


def extract_text(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        raise ValueError(f"Unsupported file type {ext!r}. Supported: {', '.join(supported_extensions())}")
    return parser(data).strip()


@register_parser(".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".feature", ".rst")
def _plain(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


@register_parser(".html", ".htm")
def _html(data: bytes) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", data.decode("utf-8", errors="replace"))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))


@register_parser(".csv", ".tsv")
def _csv(data: bytes) -> str:
    text = data.decode("utf-8-sig", errors="replace")
    dialect = csv.excel_tab if text.count("\t") > text.count(",") else csv.excel
    return "\n".join(" | ".join(c.strip() for c in row) for row in csv.reader(io.StringIO(text), dialect))


@register_parser(".pdf")
def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


@register_parser(".xlsx", ".xlsm")
def _xlsx(data: bytes) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        rows = [" | ".join("" if c is None else str(c) for c in row) for row in ws.iter_rows(values_only=True)]
        parts.append(f"## Sheet: {ws.title}\n" + "\n".join(r for r in rows if r.strip(" |")))
    return "\n\n".join(parts)


@register_parser(".docx")
def _docx(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)
