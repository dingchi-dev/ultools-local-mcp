"""文件系统工具（4 个）。

全部分级：
  ult_fs_list            L0  按句柄枚举，条目过滤敏感名（只计数不泄名）
  ult_fs_stat            L0  句柄取元信息；可选 SHA256（同一句柄读取）
  ult_fs_read_text       L0  句柄读取文本；非文本检测；超限报错
  ult_fs_write_text_new  L1  O_EXCL 原子新建；目标已存在直接拒绝，无覆盖能力
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from .. import audit, errors, winfs
from ..policy import MODE_CREATE, MODE_LIST, MODE_READ, MODE_STAT
from ..registry import Ctx, ToolSpec, register

# ---------------------------------------------------------------------------
# 公共
# ---------------------------------------------------------------------------
def _rel(path_str: str, ctx: Ctx) -> str:
    """日志用的相对路径（不记录白名单外的绝对路径）。"""
    p = os.path.normcase(os.path.abspath(path_str))
    for a in ctx.policy.allowlist:
        an = os.path.normcase(os.path.abspath(a))
        if p == an:
            return "."
        if p.startswith(os.path.join(an, "")):
            return p[len(os.path.join(an, "")) :].replace(os.sep, "/")
    return "<outside>"


def _iso(ns: int) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(ns / 1e9).astimezone().isoformat(timespec="seconds")


def _suggest_available_name(parent_real: str, name: str, limit: int = 20) -> str | None:
    """在**不创建任何文件**的前提下，探测一个当前不冲突的同目录路径。

    仅做只读存在性检查；返回完整路径。找不到可用名字时返回 None。
    """
    stem, ext = os.path.splitext(name)
    for i in range(2, limit + 2):
        candidate = os.path.join(parent_real, f"{stem}_{i}{ext}")
        if not os.path.lexists(candidate):
            return candidate
    return None


# ---------------------------------------------------------------------------
# 1. ult_fs_list
# ---------------------------------------------------------------------------
LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "max_entries": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
    },
    "required": ["path"],
    "additionalProperties": False,
}


def fs_list(args: dict, ctx: Ctx) -> dict:
    max_entries = int(args.get("max_entries", ctx.policy.limits.default_list_entries))
    target = args["path"]

    ctx.policy.check_access(target, mode=MODE_LIST, tool="ult_fs_list")

    vh = winfs.open_dir_verified(target, verify=ctx.policy.verifier())
    try:
        rel_prefix = ctx.policy.rel_parts(vh.real_path)
        entries, filtered, truncated = winfs.enumerate_dir(
            vh,
            rel_prefix=rel_prefix,
            is_sensitive=lambda parts: ctx.policy.hide_entry(vh.real_path, parts),
            max_entries=max_entries,
        )
    finally:
        winfs.close_handle(vh)

    items = []
    for e in entries:
        item = {
            "name": e.name,
            "type": "dir" if e.is_dir else ("link" if e.is_reparse else "file"),
        }
        if e.size is not None:
            item["size"] = e.size
        items.append(item)

    return {
        "path": _rel(vh.real_path, ctx),
        "entries": items,
        "count": len(items),
        "filtered_count": filtered,   # 只有数量，不含被过滤名称
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# 2. ult_fs_stat
# ---------------------------------------------------------------------------
STAT_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "with_hash": {"type": "boolean", "default": False},
    },
    "required": ["path"],
    "additionalProperties": False,
}


def fs_stat(args: dict, ctx: Ctx) -> dict:
    target = args["path"]
    with_hash = bool(args.get("with_hash", False))

    ctx.policy.check_access(target, mode=MODE_STAT, tool="ult_fs_stat")

    is_dir = os.path.isdir(target)
    vh = (
        winfs.open_dir_verified(target, verify=ctx.policy.verifier())
        if is_dir
        else winfs.open_file_verified(target, verify=ctx.policy.verifier())
    )
    try:
        out = {
            "path": _rel(vh.real_path, ctx),
            "exists": True,
            "type": "dir" if vh.is_dir else "file",
            "is_reparse_point": vh.is_reparse,
            "nlinks": vh.nlinks,
            "file_id": ".".join(str(x) for x in vh.file_id),
        }
        if not vh.is_dir:
            data = None
            if with_hash:
                limit = ctx.policy.limits.max_stat_hash_bytes
                data = winfs.read_all_from_handle(vh, max_bytes=limit)
                out["sha256"] = hashlib.sha256(data).hexdigest()
                out["size"] = len(data)
            else:
                st = os.stat(vh.real_path)
                out["size"] = st.st_size
                out["mtime"] = _iso(st.st_mtime_ns)
                out["ctime"] = _iso(st.st_ctime_ns)
        else:
            out["size"] = None
    finally:
        winfs.close_handle(vh)

    return out


# ---------------------------------------------------------------------------
# 3. ult_fs_read_text
# ---------------------------------------------------------------------------
READ_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "max_bytes": {"type": "integer", "minimum": 1, "maximum": 5242880, "default": 1048576},
        "encoding": {"type": "string", "enum": ["auto", "utf-8", "utf-8-sig", "gbk"], "default": "auto"},
        "with_head_tail": {"type": "boolean", "default": False},
    },
    "required": ["path"],
    "additionalProperties": False,
}

_HEAD_TAIL_CHARS = 2000


def _decode(raw: bytes, enc: str) -> tuple[str, str]:
    candidates = [enc] if enc != "auto" else ["utf-8-sig", "utf-8", "gbk"]
    last: Exception | None = None
    for c in candidates:
        try:
            return raw.decode(c), c
        except UnicodeDecodeError as exc:
            last = exc
    raise errors.ToolError(
        errors.E_NOT_TEXT,
        "无法按候选编码解码，可能不是文本文件",
        hint=str(last) if last else None,
    )


def fs_read_text(args: dict, ctx: Ctx) -> dict:
    target = args["path"]
    max_bytes = int(args.get("max_bytes", ctx.policy.limits.default_read_bytes))
    max_bytes = min(max_bytes, ctx.policy.limits.max_read_bytes)
    enc = args.get("encoding", "auto")
    head_tail = bool(args.get("with_head_tail", False))

    ctx.policy.check_access(target, mode=MODE_READ, tool="ult_fs_read_text")

    vh = winfs.open_file_verified(target, verify=ctx.policy.verifier())
    try:
        raw = winfs.read_all_from_handle(vh, max_bytes=max_bytes)
        real = vh.real_path
    finally:
        winfs.close_handle(vh)

    if b"\x00" in raw[:8192]:
        raise errors.ToolError(errors.E_NOT_TEXT, "内容含 NUL 字节，判定为二进制文件")

    text, used = _decode(raw, enc)

    truncated = False
    if head_tail and len(text) > _HEAD_TAIL_CHARS * 2:
        text = text[:_HEAD_TAIL_CHARS] + "\n…（中间省略）…\n" + text[-_HEAD_TAIL_CHARS:]
        truncated = True

    return {
        "path": _rel(real, ctx),
        "encoding": used,
        "size": len(raw),
        "chars": len(text),
        "content": text,
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# 4. ult_fs_write_text_new
# ---------------------------------------------------------------------------
WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "content": {"type": "string", "maxLength": 1048576},
        "encoding": {"type": "string", "enum": ["utf-8", "utf-8-sig", "gbk"], "default": "utf-8"},
    },
    "required": ["path", "content"],
    "additionalProperties": False,   # 明确不接受 overwrite 等字段
}


def fs_write_text_new(args: dict, ctx: Ctx) -> dict:
    target = args["path"]
    content = args["content"]
    enc = args.get("encoding", "utf-8")

    try:
        payload = content.encode(enc)
    except UnicodeEncodeError as exc:
        raise errors.ArgsError(errors.E_BAD_ARGS, "所选编码无法表示输入字符") from exc
    if len(payload) > ctx.policy.limits.max_write_bytes:
        raise errors.ToolError(
            errors.E_TOO_LARGE,
            f"内容超过写入上限 {ctx.policy.limits.max_write_bytes} 字节",
        )

    ctx.policy.check_access(target, mode=MODE_CREATE, tool="ult_fs_write_text_new")

    real_target = os.path.realpath(os.path.abspath(target))
    parent = os.path.dirname(real_target)
    name = os.path.basename(real_target)

    if not name:
        raise errors.ArgsError(errors.E_BAD_ARGS, "路径缺少文件名")

    # 父目录必须已存在（第一版无 mkdir 工具）
    if os.path.isdir(real_target):
        raise errors.PolicyError(errors.E_IS_A_DIRECTORY, "目标是目录，不能作为文件写入")

    ph = winfs.open_dir_verified(parent, verify=ctx.policy.verifier())
    try:
        parent_real = ph.real_path
        parent_id = ph.file_id
    finally:
        winfs.close_handle(ph)

    try:
        fd, vh = winfs.create_new_file_verified(parent_real, name, verify=ctx.policy.verifier())
    except errors.ExistsError as exc:
        suggestion = _suggest_available_name(parent_real, name)
        raise errors.ExistsError(
            errors.E_EXISTS,
            "目标已存在，本工具不覆盖",
            hint=(
                f"可改用不冲突的路径：{suggestion}（仅为建议，创建时仍会做独占性检查）"
                if suggestion
                else "同目录下未找到可用的备用名，请自行指定一个新的文件名"
            ),
            extra={"suggested_path": suggestion} if suggestion else None,
        ) from exc
    try:
        pending = memoryview(payload)
        while pending:
            count = os.write(fd, pending)
            if count <= 0:
                raise errors.ToolError(errors.E_INTERNAL, "写入中断，请检查新文件")
            pending = pending[count:]
        os.fsync(fd)
        real_new = vh.real_path
        written = len(payload)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        winfs.close_handle(vh)

    # 复验父目录未被替换
    ph2 = winfs.open_dir_verified(parent_real, verify=ctx.policy.verifier())
    try:
        if ph2.file_id != parent_id:
            raise errors.PolicyError(
                errors.E_PATH_RACE_DETECTED,
                "写入期间父目录发生变化",
            )
    finally:
        winfs.close_handle(ph2)

    return {
        "path": _rel(real_new, ctx),
        "bytes": written,
        "encoding": enc,
        "created": True,
    }


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
register(ToolSpec(
    name="ult_fs_list", group="fs", risk="L0",
    description=(
        "列出目录内容（不递归）。按目录句柄枚举，不跟随符号链接/junction；"
        "命中敏感规则的条目会被过滤，只返回 filtered_count，不返回其名称。"
    ),
    input_schema=LIST_SCHEMA, handler=fs_list,
))

register(ToolSpec(
    name="ult_fs_stat", group="fs", risk="L0",
    description=(
        "读取单个文件或目录的元信息（大小、类型、是否为重解析点、硬链接数、文件 ID）。"
        "可选计算 SHA256（上限受策略约束）。不读取正文内容。"
    ),
    input_schema=STAT_SCHEMA, handler=fs_stat,
))

register(ToolSpec(
    name="ult_fs_read_text", group="fs", risk="L0",
    description=(
        "读取纯文本文件。⚠️ 读取的内容会返回给 AI 客户端，可能被发送至云端模型服务商；"
        "请勿用于机密文件。超过上限直接报错，不做静默截断。"
    ),
    input_schema=READ_SCHEMA, handler=fs_read_text,
))

register(ToolSpec(
    name="ult_fs_write_text_new", group="fs", risk="L1",
    description=(
        "新建文本文件。**不具备覆盖能力**：目标已存在时直接返回 E_EXISTS。"
        "父目录必须已存在。"
    ),
    input_schema=WRITE_SCHEMA, handler=fs_write_text_new,
))
