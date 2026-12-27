"""Office 文档工具（2 个，均 L0 只读）。

  ult_office_excel_read  读 xlsx（read_only 模式，不执行宏）
  ult_office_word_read   读 docx（段落 + 表格上限）

依赖：openpyxl / python-docx（由安装器提供）。
"""
from __future__ import annotations

from datetime import date, time, timedelta

from .. import errors
from .documents import snapshot
from ..registry import Ctx, ToolSpec, register

EXCEL_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "sheet": {"type": "string"},
        "header_row": {"type": "integer", "minimum": 1, "default": 1},
        "max_rows": {"type": "integer", "minimum": 1, "maximum": 5000, "default": 200},
        "max_cols": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
        "list_sheets": {"type": "boolean", "default": False},
    },
    "required": ["path"],
    "additionalProperties": False,
}

WORD_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "include_tables": {"type": "boolean", "default": True},
        "max_chars": {"type": "integer", "minimum": 1, "maximum": 200000, "default": 50000},
        "max_tables": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
    },
    "required": ["path"],
    "additionalProperties": False,
}


def _value(v):
    if isinstance(v, (date, time)):
        return v.isoformat()
    return str(v) if isinstance(v, timedelta) else v


def excel_read(args: dict, ctx: Ctx) -> dict:
    relative, stream = snapshot(args["path"], ctx, "ult_office_excel_read")

    try:
        import openpyxl
    except ImportError as exc:
        raise errors.ToolError(errors.E_DEPENDENCY_MISSING, "需要 openpyxl") from exc

    try:
        wb = openpyxl.load_workbook(stream, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise errors.ToolError(errors.E_NOT_EXCEL, f"无法作为 xlsx 打开: {type(exc).__name__}") from exc

    try:
        sheets = list(wb.sheetnames)
        if args.get("list_sheets") and not args.get("_force_read"):
            return {"path": relative, "sheets": sheets, "sheet": None,
                    "headers": [], "rows": [], "row_count": 0, "truncated": False}

        name = args.get("sheet") or sheets[0]
        if name not in sheets:
            raise errors.ToolError(errors.E_SHEET_NOT_FOUND, f"找不到工作表: {name}")

        ws = wb[name]
        max_rows = min(ctx.policy.limits.max_excel_rows, args["max_rows"])
        max_cols = min(ctx.policy.limits.max_excel_cols, args["max_cols"])
        header_row = int(args.get("header_row", 1))

        rows: list[list] = []
        truncated = bool(ws.max_column and ws.max_column > max_cols)
        remaining = ctx.policy.limits.max_document_chars
        for r_i, row in enumerate(ws.iter_rows(values_only=True, min_row=header_row,
                                               max_col=min(ws.max_column or max_cols, max_cols)),
                                  start=header_row):
            ctx.checkpoint()
            if r_i > header_row + max_rows:
                truncated = True
                break
            values = [_value(v) for v in row]
            remaining -= sum(len(str(v)) for v in values if v is not None)
            if remaining < 0:
                truncated = True
                break
            rows.append(values)

        headers = rows[0] if rows else []
        data_rows = rows[1:] if len(rows) > 1 else []
    finally:
        wb.close()

    return {
        "path": relative,
        "sheets": sheets,
        "sheet": name,
        "headers": [str(h) if h is not None else "" for h in headers],
        "rows": data_rows,
        "row_count": len(data_rows),
        "truncated": truncated,
    }


def word_read(args: dict, ctx: Ctx) -> dict:
    relative, stream = snapshot(args["path"], ctx, "ult_office_word_read")

    try:
        import docx
    except ImportError as exc:
        raise errors.ToolError(errors.E_DEPENDENCY_MISSING, "需要 python-docx") from exc

    try:
        doc = docx.Document(stream)
    except Exception as exc:  # noqa: BLE001
        raise errors.ToolError(errors.E_NOT_DOCX, f"无法作为 docx 打开: {type(exc).__name__}") from exc

    max_chars = min(ctx.policy.limits.max_word_chars, args["max_chars"])
    max_tables = min(ctx.policy.limits.max_word_tables, args["max_tables"])
    include_tables = bool(args.get("include_tables", True))

    paras: list[str] = []
    used = 0
    truncated = False
    for p in doc.paragraphs:
        ctx.checkpoint()
        t = p.text
        if not t.strip():
            continue
        if used + len(t) > max_chars:
            if used < max_chars:
                paras.append(t[:max_chars - used])
            used = max_chars
            truncated = True
            break
        paras.append(t)
        used += len(t)

    tables: list[dict] = []
    if include_tables:
        for idx, tb in enumerate(doc.tables):
            if idx >= max_tables or used >= max_chars:
                truncated = True
                break
            rows = []
            for row in tb.rows:
                ctx.checkpoint()
                cells = [c.text for c in row.cells]
                cost = sum(max(1, len(cell)) for cell in cells)
                if used + cost > max_chars:
                    truncated = True
                    used = max_chars
                    break
                rows.append(cells)
                used += cost
            tables.append({"index": idx, "rows": rows})

    return {
        "path": relative,
        "paragraphs": paras,
        "paragraph_count": len(paras),
        "tables": tables,
        "table_count": len(tables),
        "truncated": truncated,
    }


register(ToolSpec(
    name="ult_office_excel_read", group="office", risk="L0",
    description=(
        "读取 Excel(.xlsx) 为结构化数据（表头 + 行）。只读模式打开，不执行宏、不写回。"
        "⚠️ 内容会返回给 AI 客户端，可能被发送至云端模型服务商。"
    ),
    input_schema=EXCEL_SCHEMA, handler=excel_read,
))

register(ToolSpec(
    name="ult_office_word_read", group="office", risk="L0",
    description=(
        "读取 Word(.docx) 的段落与表格（有字符/表格数量上限）。只读，不执行宏。"
        "⚠️ 内容会返回给 AI 客户端，可能被发送至云端模型服务商。"
    ),
    input_schema=WORD_SCHEMA, handler=word_read,
))
