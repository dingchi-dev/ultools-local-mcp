"""Shared paths and configuration for CLI, stdio and the desktop application."""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

from . import audit, errors, policy

_SOURCE = Path(__file__).resolve().parents[2]
_EDITABLE = (_SOURCE / "src" / "ultools" / "runtime.py").is_file()
_HOME = _SOURCE if _EDITABLE else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ULTools"
_TEMPLATE = _SOURCE / "config" / "policy.yaml"


def config_path() -> Path:
    """Writable target. Do not overwrite the tracked sample on first run."""
    if "ULTOOLS_CONFIG" in os.environ:
        path = Path(os.environ["ULTOOLS_CONFIG"])
        if not path.is_absolute():
            raise ValueError("ULTOOLS_CONFIG 必须是绝对路径")
        return path
    return _HOME / "config" / "policy.local.yaml"


def _source_path() -> Path:
    path = config_path()
    if not path.exists() and "ULTOOLS_CONFIG" not in os.environ and _EDITABLE:
        return _TEMPLATE
    return path


def log_dir() -> Path:
    return _HOME / "logs"


def audit_log(pol: policy.Policy) -> audit.AuditLog:
    return audit.AuditLog(log_dir(), max_file_bytes=pol.audit_bytes, keep_days=pol.audit_days)


def validate(cfg: dict) -> policy.Policy:
    from . import tools  # noqa: F401 - load all public tool names before validation

    try:
        return policy.policy_from_dict(cfg)
    except (re.error, TypeError, errors.ToolError) as exc:
        raise ValueError("目录或敏感名配置无效") from exc


def read_config(path: Path | None = None) -> dict:
    import yaml

    source = path or _source_path()
    try:
        cfg = yaml.safe_load(source.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ValueError("找不到策略文件，请初始化配置") from exc
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ValueError("无法读取策略，请检查文件权限、编码和 YAML 格式") from exc
    validate(cfg)
    return cfg


def save_config(cfg: dict) -> Path:
    import yaml

    validate(cfg)
    target = config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    content = yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        temp_path.write_text(content, encoding="utf-8", newline="\n")
        os.replace(temp_path, target)
    finally:
        temp_path.unlink(missing_ok=True)
    return target


def load_policy() -> policy.Policy:
    """Invalid config still permits a diagnostic health check, with zero file access."""
    try:
        if not _source_path().exists():
            return policy.Policy(config_status="missing", config_error="未找到策略文件")
        return validate(read_config())
    except ImportError:
        return policy.Policy(config_status="dependency_missing", config_error="需要安装 PyYAML")
    except (ValueError, OSError) as exc:
        return policy.Policy(config_status="invalid", config_error=str(exc))


def client_config() -> dict:
    # A GUI launched by pythonw still needs a real stdio console interpreter.
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    return {
        "command": str(executable),
        "args": ["-m", "ultools.mcp_server"],
        "env": {
            "PYTHONUTF8": "1",
            **({"ULTOOLS_CONFIG": str(config_path())} if "ULTOOLS_CONFIG" in os.environ else {}),
        },
    }
