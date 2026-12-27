"""统一错误码与异常类型。

设计原则：
- 所有面向客户端的失败都用 ToolError（含稳定 code）
- 堆栈只进日志，绝不回传客户端
- 策略类失败用 PolicyError 子类，便于审计统计
"""
from __future__ import annotations

from typing import Final

# ---------------------------------------------------------------------------
# 错误码常量
# ---------------------------------------------------------------------------
E_BAD_ARGS: Final = "E_BAD_ARGS"
E_PATH_OUTSIDE_ALLOWLIST: Final = "E_PATH_OUTSIDE_ALLOWLIST"
E_PATH_DENIED: Final = "E_PATH_DENIED"
E_PATH_REPARSE_DETECTED: Final = "E_PATH_REPARSE_DETECTED"
E_PATH_SYMLINK_DENIED: Final = "E_PATH_SYMLINK_DENIED"
E_PATH_HARDLINK_DENIED: Final = "E_PATH_HARDLINK_DENIED"
E_PATH_RACE_DETECTED: Final = "E_PATH_RACE_DETECTED"
E_PATH_UNVERIFIABLE: Final = "E_PATH_UNVERIFIABLE"
E_SENSITIVE_DENIED: Final = "E_SENSITIVE_DENIED"
E_NOT_FOUND: Final = "E_NOT_FOUND"
E_NOT_A_DIRECTORY: Final = "E_NOT_A_DIRECTORY"
E_IS_A_DIRECTORY: Final = "E_IS_A_DIRECTORY"
E_EXISTS: Final = "E_EXISTS"
E_TOO_LARGE: Final = "E_TOO_LARGE"
E_TOO_MANY_ENTRIES: Final = "E_TOO_MANY_ENTRIES"
E_NOT_TEXT: Final = "E_NOT_TEXT"
E_NOT_EXCEL: Final = "E_NOT_EXCEL"
E_CONFIG: Final = "E_CONFIG"
E_TOOL_DISABLED: Final = "E_TOOL_DISABLED"
E_NOT_PDF: Final = "E_NOT_PDF"
E_NOT_PPTX: Final = "E_NOT_PPTX"
E_NOT_DOCX: Final = "E_NOT_DOCX"
E_SHEET_NOT_FOUND: Final = "E_SHEET_NOT_FOUND"
E_RATE_LIMIT: Final = "E_RATE_LIMIT"
E_ENUM_FAILED: Final = "E_ENUM_FAILED"
E_ROLLBACK_FAILED: Final = "E_ROLLBACK_FAILED"
E_EXTERNAL_FAILED: Final = "E_EXTERNAL_FAILED"
E_TIMEOUT: Final = "E_TIMEOUT"
E_INTERNAL: Final = "E_INTERNAL"

#: 依赖缺失（例如未安装 PyYAML 时加载配置）
E_DEPENDENCY_MISSING: Final = "E_DEPENDENCY_MISSING"

#: 第一版不会产生、但接口预留的码（L2+ 审批）
E_APPROVAL_PENDING: Final = "E_APPROVAL_PENDING"
E_APPROVAL_DENIED: Final = "E_APPROVAL_DENIED"


class ToolError(Exception):
    """面向客户端的结构化错误。"""

    code: str = E_INTERNAL
    default_hint: str | None = None

    def __init__(
        self,
        code: str | None = None,
        message: str = "",
        hint: str | None = None,
        extra: dict | None = None,
    ) -> None:
        self.code = code or type(self).code
        self.message = message or self.code
        self.hint = hint if hint is not None else type(self).default_hint
        #: 附加的结构化字段（如 suggested_path）；由 to_dict 合并进 error 对象。
        #: 注意：这只是**建议**，不改变任何实际执行语义。
        self.extra = extra or {}
        super().__init__(f"[{self.code}] {self.message}")

    def to_dict(self) -> dict:
        d: dict = {"code": self.code, "message": self.message}
        if self.hint:
            d["hint"] = self.hint
        if self.extra:
            d.update(self.extra)
        return d


class PolicyError(ToolError):
    """策略层拒绝（路径/敏感名/限额/竞争）。"""

    code = E_PATH_DENIED


class ArgsError(ToolError):
    """入参不符合 schema。"""

    code = E_BAD_ARGS


class NotFoundError(ToolError):
    code = E_NOT_FOUND


class ExistsError(ToolError):
    code = E_EXISTS
