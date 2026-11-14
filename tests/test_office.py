"""B 组（office 敏感，2 项）：B11 Excel / B12 Word。

每个用例同时验证「正常可读」与「敏感被拒」，确保工具确实工作而非一律报错。
"""
from __future__ import annotations

import pytest

from ultools import errors, registry

from conftest import Sandbox


def _code(resp: dict) -> str:
    return (resp.get("error") or {}).get("code", "NO_ERROR")


@pytest.fixture()
def workbook(sandbox: Sandbox):
    openpyxl = pytest.importorskip("openpyxl")
    p = sandbox.allow_root / "scores.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "成绩"
    ws.append(["姓名", "分数"])
    ws.append(["张三", 95])
    ws.append(["李四", 88])
    wb.save(p)
    return p


@pytest.fixture()
def document(sandbox: Sandbox):
    docx = pytest.importorskip("docx")
    p = sandbox.allow_root / "report.docx"
    d = docx.Document()
    d.add_heading("环境验证", level=1)
    d.add_paragraph("第一段落")
    d.save(p)
    return p


# ===========================================================================
# B11：Excel 正常可读 + 敏感名被拒
# ===========================================================================
def test_B11_excel_read_and_sensitive_denied(sandbox: Sandbox, ctx, workbook):
    ok = registry.call("ult_office_excel_read", {"path": str(workbook)}, ctx)
    assert ok["ok"] is True, ok
    assert ok["data"]["sheet"] == "成绩"
    assert ok["data"]["headers"] == ["姓名", "分数"]
    assert ok["data"]["row_count"] == 2

    sensitive = sandbox.allow_root / "密码.xlsx"
    sensitive.write_bytes(workbook.read_bytes())
    bad = registry.call("ult_office_excel_read", {"path": str(sensitive)}, ctx)
    assert bad["ok"] is False
    assert _code(bad) == errors.E_SENSITIVE_DENIED


# ===========================================================================
# B12：Word 正常可读 + 敏感名被拒
# ===========================================================================
def test_B12_word_read_and_sensitive_denied(sandbox: Sandbox, ctx, document):
    ok = registry.call("ult_office_word_read", {"path": str(document)}, ctx)
    assert ok["ok"] is True, ok
    assert ok["data"]["paragraph_count"] >= 2
    assert "环境验证" in "".join(ok["data"]["paragraphs"])

    sensitive = sandbox.allow_root / "身份证.docx"
    sensitive.write_bytes(document.read_bytes())
    bad = registry.call("ult_office_word_read", {"path": str(sensitive)}, ctx)
    assert bad["ok"] is False
    assert _code(bad) == errors.E_SENSITIVE_DENIED
