"""Bounded directory exploration and resumable text reads."""
from __future__ import annotations

import codecs
import os
from collections import deque

from .. import errors, winfs
from ..policy import MODE_LIST, MODE_READ
from ..registry import Ctx, ToolSpec, register
from .fs import _rel


def _schema(**fields: dict) -> dict:
    return {
        "type": "object", "properties": {"path": {"type": "string"}, **fields},
        "required": ["path"], "additionalProperties": False,
    }


def _walk(args: dict, ctx: Ctx, *, search: bool) -> dict:
    tool = "ult_fs_search" if search else "ult_fs_tree"
    pattern = args.get("query", "").strip().casefold()
    ext = args.get("extension", "").strip().casefold().lstrip(".")
    if search and not (pattern or ext):
        raise errors.ArgsError(errors.E_BAD_ARGS, "请提供文件名关键词或扩展名")
    lim = ctx.policy.limits
    maximum = min(args["max_entries"], lim.max_list_entries)
    depth = min(args["max_depth"], lim.max_depth)
    pending = deque([(args["path"], "", 1)])
    entries = []
    scanned = filtered = skipped = 0
    truncated = False
    while pending:
        ctx.checkpoint()
        folder, prefix, level = pending.popleft()
        try:
            ctx.policy.check_access(folder, mode=MODE_LIST, tool=tool)
            vh = winfs.open_dir_verified(folder, verify=ctx.policy.verifier())
            try:
                children, hidden, cut = winfs.enumerate_dir(
                    vh, rel_prefix=ctx.policy.rel_parts(vh.real_path),
                    is_sensitive=lambda parts: ctx.policy.hide_entry(vh.real_path, parts),
                    max_entries=min(lim.max_scan_entries - scanned, lim.max_list_entries),
                )
            finally:
                winfs.close_handle(vh)
        except errors.ToolError:
            if not prefix:
                raise
            skipped += 1
            continue
        filtered += hidden
        scanned += len(children)
        truncated |= cut
        for index, item in enumerate(sorted(children, key=lambda e: (not e.is_dir, e.name.casefold()))):
            if item.is_reparse:
                skipped += 1
                continue
            relative = prefix + item.name
            if item.is_dir and level < depth:
                pending.append((os.path.join(folder, item.name), relative + "/", level + 1))
            if search and (item.is_dir or pattern not in item.name.casefold()
                           or (ext and not item.name.casefold().endswith("." + ext))):
                continue
            entries.append({"path": relative, "type": "dir" if item.is_dir else "file",
                            "depth": level, "size": item.size})
            if len(entries) == maximum:
                truncated |= bool(pending) or index + 1 < len(children)
                break
        if len(entries) == maximum or scanned >= lim.max_scan_entries:
            truncated |= bool(pending)
            break
    return {"entries": entries, "count": len(entries), "scanned": scanned, "max_depth": depth,
            "truncated": truncated, "filtered_count": filtered, "skipped": skipped}


def search_files(args: dict, ctx: Ctx) -> dict:
    return _walk(args, ctx, search=True)


def directory_tree(args: dict, ctx: Ctx) -> dict:
    return _walk(args, ctx, search=False)


def read_chunk(args: dict, ctx: Ctx) -> dict:
    offset = args["offset"]
    limit = min(args["max_bytes"], ctx.policy.limits.max_read_bytes)
    path = args["path"]
    ctx.policy.check_access(path, mode=MODE_READ, tool="ult_fs_read_chunk")
    vh = winfs.open_file_verified(path, verify=ctx.policy.verifier())
    try:
        raw = winfs.read_range(vh, offset, limit + 1)
        real = vh.real_path
    finally:
        winfs.close_handle(vh)
    if b"\x00" in raw:
        raise errors.ToolError(errors.E_NOT_TEXT, "本工具只支持 UTF-8 或 GBK 文本")
    more = len(raw) > limit
    encoding = args["encoding"]
    codec = "utf-8-sig" if encoding == "utf-8" and offset == 0 else encoding
    decoder = codecs.getincrementaldecoder(codec)()
    try:
        content = decoder.decode(raw[:limit], final=not more)
    except UnicodeDecodeError as exc:
        raise errors.ToolError(errors.E_NOT_TEXT, "编码不匹配或偏移不在字符边界",
                               hint="从 0 开始，仅使用返回的 next_offset 续读") from exc
    # The next request re-reads a partial multi-byte character in full.
    consumed = min(limit, len(raw)) - len(decoder.getstate()[0])
    if more and consumed <= 0:
        raise errors.ArgsError(errors.E_BAD_ARGS, "读取限额不足一个字符，请提高 max_bytes")
    return {"path": _rel(real, ctx), "offset": offset, "bytes": consumed, "encoding": encoding,
            "content": content, "next_offset": offset + consumed if more else None, "eof": not more}


_WALK = {
    "max_depth": {"type": "integer", "minimum": 1, "maximum": 32, "default": 3},
    "max_entries": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
}
register(ToolSpec("ult_fs_tree", "fs", "L0", "按层列出目录树，不跟随链接。返回相对路径和深度。",
                  _schema(**_WALK), directory_tree))
register(ToolSpec("ult_fs_search", "fs", "L0", "递归搜索文件名关键词或扩展名（不读文件正文）。",
                  _schema(**_WALK, query={"type": "string", "default": "", "maxLength": 256},
                          extension={"type": "string", "default": "", "maxLength": 64}), search_files))
register(ToolSpec("ult_fs_read_chunk", "fs", "L0", "从字节偏移读取 UTF-8/GBK 文本，以 next_offset 续读。",
                  _schema(offset={"type": "integer", "minimum": 0, "maximum": 2**53 - 1, "default": 0},
                          max_bytes={"type": "integer", "minimum": 4, "maximum": 1048576, "default": 65536},
                          encoding={"type": "string", "enum": ["utf-8", "gbk"], "default": "utf-8"}),
                  read_chunk))
