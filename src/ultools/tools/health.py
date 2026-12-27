"""ult_health - 环境健康检查（L0，纯只读，不执行任何外部程序）。"""
from __future__ import annotations

import importlib.util
import os
import sys
import shutil
from dataclasses import asdict

from .. import __version__, errors
from ..registry import Ctx, ToolSpec, register

#: 只做存在性检查，绝不执行
_EXTERNAL = ("ffmpeg", "ffprobe", "7z")
_LIBS = ("openpyxl", "docx", "pptx", "pypdf", "yaml", "mcp", "win32api", "tkinter")

INPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}


def _lib_status(name: str) -> dict:
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return {"present": False, "version": None}
    version = None
    try:
        from importlib.metadata import version as _v

        alias = {"docx": "python-docx", "pptx": "python-pptx", "yaml": "PyYAML", "win32api": "pywin32"}.get(name, name)
        version = _v(alias)
    except Exception:  # noqa: BLE001
        version = None
    return {"present": True, "version": version}


def handler(args: dict, ctx: Ctx) -> dict:
    py_ver = ".".join(str(x) for x in sys.version_info[:3])
    in_venv = sys.prefix != sys.base_prefix

    libs = {name: _lib_status(name) for name in _LIBS}

    tools: dict[str, dict] = {}
    for name in _EXTERNAL:
        path = shutil.which(name)
        tools[name] = {
            "present": bool(path),
            "path": path,
            # 明确标注：本工具**不执行**外部程序
            "executed": False,
        }

    allow = list(ctx.policy.allowlist)
    workspace = allow[0] if allow else None

    return {
        "version": __version__,
        "ready": bool(workspace and os.path.isdir(workspace)
                      and all(v["present"] for k, v in libs.items() if k != "tkinter")),
        "missing": [k for k, v in libs.items() if not v["present"]],
        "python": {
            "version": py_ver,
            "executable": sys.executable,
            "in_venv": in_venv,
            "prefix": sys.prefix,
        },
        "libraries": libs,
        "external_tools": tools,
        "policy": {
            "loaded": ctx.policy.config_status == "loaded",
            "status": ctx.policy.config_status,
            "error": ctx.policy.config_error,
            "disabled_tools": sorted(ctx.policy.disabled_tools),
            "allowlist": allow,
            "denylist_count": len(ctx.policy.denylist),
            "sensitive_enabled": ctx.policy.sensitive_enabled,
            "sensitive_rule_count": len(ctx.policy.sensitive_patterns),
        },
        "workspace": {
            "path": workspace,
            "exists": os.path.isdir(workspace) if workspace else False,
        },
        "limits": asdict(ctx.policy.limits),
    }


SPEC = ToolSpec(
    name="ult_health",
    group="meta",
    risk="L0",
    description=(
        "环境健康检查：Python 版本、依赖库是否可用、外部程序是否存在（仅检查存在性，"
        "不执行）、策略是否加载、工作目录是否存在。不读取任何业务文件。"
        "【何时调用】仅在①用户明确要求检查环境，或②其他工具连续失败且怀疑是环境问题时调用。"
        "【不要调用】正常的读文件、列目录、读写 Excel/Word 之前**不需要**先调用本工具，"
        "这些工具自己会报出准确的错误码。"
    ),
    input_schema=INPUT_SCHEMA,
    handler=handler,
)

register(SPEC)
