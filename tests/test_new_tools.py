"""Functional tests using real files inside temporary workspaces."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import json

import pytest
from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ultools import registry
from ultools.cli import main


@pytest.fixture(autouse=True)
def clear_limiter():
    registry.reset_rate_limiter()
    yield
    registry.reset_rate_limiter()


def call(ctx, name, path, **kwargs):
    return registry.call("ult_" + name, {"path": str(path), **kwargs}, ctx)


def test_tree_and_search_do_not_disclose_denied_children(ctx, sandbox):
    root = sandbox.allow_root
    denied = root / "no-business"
    denied.mkdir()
    (denied / "hidden.txt").write_text("hidden")
    (root / "密码").mkdir()
    (root / "密码" / "hidden2.txt").touch()
    (root / "normal" / ".env").touch()
    ctx.policy.denylist += (str(denied),)
    for name, options in [("fs_search", {"extension": ".TXT"}), ("fs_tree", {})]:
        data = call(ctx, name, root, **options)["data"]
        entries = {e["path"] for e in data["entries"]}
        assert "normal/a.txt" in entries
        assert entries <= {"normal", "normal/a.txt"}
        assert data["filtered_count"] >= 3
    assert call(ctx, "fs_list", root)["data"]["count"] == 1
    assert call(ctx, "fs_search", root, query="A.", max_depth=1)["data"]["count"] == 0
    assert call(ctx, "fs_search", root)["error"]["code"] == "E_BAD_ARGS"


def test_limits_independent_of_caller_defaults(ctx, sandbox):
    ctx.policy.limits = replace(ctx.policy.limits, max_list_entries=1, max_read_bytes=2)
    root = sandbox.allow_root
    (root / "extra.txt").touch()
    for name in ("fs_list", "fs_tree"):
        assert call(ctx, name, root, max_entries=90)["data"]["count"] == 1
    assert call(ctx, "fs_read_text", root / "normal" / "a.txt")["error"]["code"] == "E_TOO_LARGE"


@pytest.mark.parametrize(("codec", "text"), [
    ("utf-8", "中英abc😊文" * 3), ("utf-8-sig", "卷首😀中文内容"), ("gbk", "x你好，世界y" * 2),
])
def test_chunks_preserve_multibyte_boundaries(ctx, sandbox, codec, text):
    path = sandbox.allow_root / "novel.txt"
    path.write_bytes(text.encode(codec))
    offset, full = 0, ""
    while True:
        data = call(ctx, "fs_read_chunk", path, offset=offset, max_bytes=5,
                    encoding="gbk" if codec == "gbk" else "utf-8")["data"]
        full += data["content"]
        if data["eof"]:
            assert data["next_offset"] is None
            break
        assert offset < data["next_offset"] <= offset + 5
        offset = data["next_offset"]
    assert full == text


def test_chunk_seeks_past_default_size_and_handles_binary(ctx, sandbox):
    path = sandbox.allow_root / "long.txt"
    path.write_bytes(b"x" * (6 * 1024**2) + b"end")
    assert call(ctx, "fs_read_chunk", path, offset=6 * 1024**2)["data"]["content"] == "end"
    path.write_bytes(b"\x00x")
    assert call(ctx, "fs_read_chunk", path)["error"]["code"] == "E_NOT_TEXT"


def test_excel_respects_limits_and_dates_are_json(ctx, sandbox):
    book = Workbook()
    book.active.append(["Date", "Value"])
    book.active.append([datetime(2026, 1, 1, 9), 34])
    book.active.append(["extra", 90])
    path = sandbox.allow_root / "report.xlsx"
    book.save(path)
    ctx.policy.limits = replace(ctx.policy.limits, max_excel_rows=1, max_excel_cols=1)
    data = call(ctx, "office_excel_read", path)["data"]
    assert data["truncated"]
    assert json.loads(json.dumps(data))["rows"] == [["2026-01-01T09:00:00"]]


def test_word_table_shares_character_budget(ctx, sandbox):
    doc = Document()
    doc.add_paragraph("AB")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Long table"
    path = sandbox.allow_root / "word.docx"
    doc.save(path)
    ctx.policy.limits = replace(ctx.policy.limits, max_word_chars=4)
    data = call(ctx, "office_word_read", path)["data"]
    assert data["truncated"] and data["paragraphs"] == ["AB"]
    assert "Long table" not in str(data)


def test_pptx_text_and_tables_paginate(ctx, sandbox):
    deck = Presentation()
    for number in (1, 2):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = f"第{number}课"
        table = slide.shapes.add_table(1, 1, Inches(0), Inches(2), Inches(2), Inches(1)).table
        table.cell(0, 0).text = "词汇"
    path = sandbox.allow_root / "课程.pptx"
    deck.save(path)
    ctx.policy.limits = replace(ctx.policy.limits, max_pages=1)
    data = call(ctx, "office_pptx_read", path)["data"]
    assert data["next_page"] == 2 and data["total_pages"] == 2
    assert "词汇" in data["pages"][0]["text"]
    data = call(ctx, "office_pptx_read", path, start_page=2, max_chars=3)["data"]
    assert data["truncated"] and data["pages"][0]["text"] == "第2课"


def test_pdf_reads_real_text_and_page_numbers(ctx, sandbox):
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=300, height=400)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (hello world) Tj ET")
    page[NameObject("/Contents")] = stream
    pdf.add_blank_page(width=300, height=400)
    path = sandbox.allow_root / "sample.pdf"
    pdf.write(path)
    data = call(ctx, "pdf_read", path, max_pages=1)["data"]
    assert data["pages"][0]["text"].strip() == "hello world"
    assert data["next_page"] == 2
    assert call(ctx, "pdf_read", path, start_page=3)["error"]["code"] == "E_BAD_ARGS"
    ctx.policy.limits = replace(ctx.policy.limits, max_document_bytes=5)
    assert call(ctx, "pdf_read", path)["error"]["code"] == "E_TOO_LARGE"


@pytest.mark.parametrize("name", ["fs_tree", "fs_search", "fs_read_chunk", "pdf_read", "office_pptx_read"])
def test_every_new_tool_checks_policy(ctx, sandbox, name):
    extra = {"query": "test"} if name == "fs_search" else {}
    assert call(ctx, name, sandbox.fake_deny, **extra)["error"]["code"] == "E_PATH_DENIED"


def test_demo_leaves_user_policy_alone(tmp_path, monkeypatch, capsys):
    target = tmp_path / "not-opened.yaml"
    monkeypatch.setenv("ULTOOLS_CONFIG", str(target))
    assert main(["demo"]) == 0
    output = capsys.readouterr().out
    assert "E_EXISTS" in output and "平均分 90" in output
    assert not target.exists()
