"""统一请求/响应数据结构。"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from . import errors


def new_call_id() -> str:
    """短调用 ID，用于日志串联。"""
    return "c_" + uuid.uuid4().hex[:16]


@dataclass(slots=True)
class ToolRequest:
    tool: str
    args: dict[str, Any]
    call_id: str = field(default_factory=new_call_id)
    client: str = "unknown"
    started: float = field(default_factory=time.monotonic)


@dataclass(slots=True)
class ToolResponse:
    ok: bool
    data: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": self.ok}
        if self.ok:
            out["data"] = self.data or {}
        else:
            out["error"] = self.error or {"code": errors.E_INTERNAL, "message": "unknown"}
        out["meta"] = self.meta
        return out


def ok(data: dict[str, Any], *, tool: str, call_id: str, duration_ms: int, **extra: Any) -> dict[str, Any]:
    meta = {"tool": tool, "call_id": call_id, "duration_ms": duration_ms}
    meta.update(extra)
    return {"ok": True, "data": data, "meta": meta}


def fail(
    err: errors.ToolError | dict[str, Any],
    *,
    tool: str,
    call_id: str,
    duration_ms: int,
) -> dict[str, Any]:
    e = err.to_dict() if isinstance(err, errors.ToolError) else err
    return {
        "ok": False,
        "error": e,
        "meta": {"tool": tool, "call_id": call_id, "duration_ms": duration_ms},
    }


@dataclass(slots=True)
class DirEntry:
    """目录枚举产生的一条记录（全部来自目录句柄，不跟随链接）。"""

    name: str
    attributes: int
    file_id: bytes
    size: int | None = None
    mtime_ns: int | None = None

    @property
    def is_reparse(self) -> bool:
        return bool(self.attributes & 0x00000400)  # FILE_ATTRIBUTE_REPARSE_POINT

    @property
    def is_dir(self) -> bool:
        return bool(self.attributes & 0x00000010)  # FILE_ATTRIBUTE_DIRECTORY


@dataclass(slots=True)
class VerifiedHandle:
    """通过句柄级校验后的对象。关闭前不得再按路径访问该对象。"""

    handle: int
    fd: int | None
    real_path: str
    volume_serial: int
    file_index_high: int
    file_index_low: int
    attributes: int
    nlinks: int
    is_dir: bool

    @property
    def file_id(self) -> tuple[int, int, int]:
        return (self.volume_serial, self.file_index_high, self.file_index_low)

    @property
    def is_reparse(self) -> bool:
        return bool(self.attributes & 0x00000400)
