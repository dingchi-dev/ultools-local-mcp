"""Read document snapshots from verified handles, never reopen paths for parsing."""
from __future__ import annotations

from io import BytesIO
from zipfile import BadZipFile, ZipFile

from .. import errors, winfs
from ..policy import MODE_READ
from ..registry import Ctx, ToolSpec, register
from .fs import _rel


def snapshot(path: str, ctx: Ctx, tool: str, *, zipped: bool = True) -> tuple[str, BytesIO]:
    ctx.policy.check_access(path, mode=MODE_READ, tool=tool)
    vh = winfs.open_file_verified(path, verify=ctx.policy.verifier())
    limit = ctx.policy.limits.max_document_bytes
    try:
        stream = BytesIO(winfs.read_all_from_handle(vh, max_bytes=limit))
        name = _rel(vh.real_path, ctx)
    finally:
        winfs.close_handle(vh)
    if zipped:
        try:
            with ZipFile(stream) as archive:
                members = archive.infolist()
                if len(members) > 5000 or sum(m.file_size for m in members) > limit * 8:
                    raise errors.ToolError(errors.E_TOO_LARGE, "Office 解压大小或文件数量超过限制")
        except BadZipFile as exc:
            code = {"ult_office_word_read": errors.E_NOT_DOCX, "ult_office_pptx_read": errors.E_NOT_PPTX}
            raise errors.ToolError(code.get(tool, errors.E_NOT_EXCEL), "文件不是可读取的 Office 文档") from exc
        stream.seek(0)
    return name, stream


def _slide_text(slide):
    def walk(shapes):
        for shape in shapes:
            if shape.has_text_frame:
                yield shape.text
            elif shape.has_table:
                for row in shape.table.rows:
                    yield " | ".join(cell.text for cell in row.cells)
            elif hasattr(shape, "shapes"):
                yield from walk(shape.shapes)
    return "\n".join(t for t in walk(slide.shapes) if t.strip())


def _pages(args: dict, ctx: Ctx, *, pdf: bool) -> dict:
    tool = "ult_pdf_read" if pdf else "ult_office_pptx_read"
    path, stream = snapshot(args["path"], ctx, tool, zipped=not pdf)
    try:
        if pdf:
            from pypdf import PdfReader
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise errors.ToolError(errors.E_NOT_PDF, "不支持加密 PDF")
            pages = reader.pages
        else:
            from pptx import Presentation
            pages = Presentation(stream).slides
        total = len(pages)
        start = args["start_page"] - 1
        if start >= total:
            raise errors.ArgsError(errors.E_BAD_ARGS, "起始页超出文档范围")
        limit = ctx.policy.limits
        remaining = min(limit.max_document_chars, args["max_chars"])
        stop = min(total, start + min(limit.max_pages, args["max_pages"]))
        result = []
        clipped = False
        for index in range(start, stop):
            ctx.checkpoint()
            page = pages[index]
            text = (page.extract_text() or "") if pdf else _slide_text(page)
            clipped = len(text) > remaining
            result.append({"number": index + 1, "text": text[:remaining], "truncated": clipped})
            remaining -= len(text[:remaining])
            if not remaining:
                break
        last = result[-1]["number"]
        return {"path": path, "total_pages": total, "pages": result, "truncated": clipped or last < total,
                "next_page": last + 1 if last < total else None}
    except errors.ToolError:
        raise
    except ImportError as exc:
        raise errors.ToolError(errors.E_DEPENDENCY_MISSING, "请重新安装文档依赖") from exc
    except Exception as exc:
        code = errors.E_NOT_PDF if pdf else errors.E_NOT_PPTX
        raise errors.ToolError(code, "无法读取文档，请检查格式和文件完整性") from exc


def pdf_read(args: dict, ctx: Ctx) -> dict:
    return _pages(args, ctx, pdf=True)


def pptx_read(args: dict, ctx: Ctx) -> dict:
    return _pages(args, ctx, pdf=False)


PAGES_SCHEMA = {
    "type": "object", "required": ["path"], "additionalProperties": False,
    "properties": {
        "path": {"type": "string"},
        "start_page": {"type": "integer", "minimum": 1, "default": 1},
        "max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10},
        "max_chars": {"type": "integer", "minimum": 1, "maximum": 200000, "default": 50000},
    },
}

register(ToolSpec("ult_pdf_read", "office", "L0", "分页提取 PDF 文字层，不执行 OCR。", PAGES_SCHEMA, pdf_read))
register(ToolSpec("ult_office_pptx_read", "office", "L0", "按页读取 PPTX 文本和表格。", PAGES_SCHEMA, pptx_read))
