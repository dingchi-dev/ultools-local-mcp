"""访问策略：路径白/黑名单、敏感名、限额。

依赖分类（明确标注）：
  - 本模块的核心逻辑（Policy / check_access / verify_real_path / is_sensitive_segments）
    仅使用标准库 -> 可导入、可运行、可测试
  - load_policy_yaml() 读取 YAML 配置文件时 **需要 PyYAML**（延迟导入，缺失时抛
    PolicyError(E_PYYAML_MISSING)），因此「从 YAML 加载」这一路径在 PyYAML 安装前不可用。

安全边界（硬编码，无法通过配置移除）：
  - HARDCODED_DENY 中的路径在任何模式下都拒绝
"""
from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import errors, winfs

#: 永久禁令：写在这里的路径，即使 policy.yaml 被删改、即使以编程方式构造 Policy，也必须拒绝。
#: 默认留空；如需永久禁止某个目录（例如私人文件夹），把绝对路径加进来，如 ("D:\\private",)。
HARDCODED_DENY: tuple[str, ...] = ()

#: 白名单默认值。默认 **拒绝一切**：实际白名单请写在 config/policy.yaml 的 allowlist 里。
DEFAULT_ALLOW: tuple[str, ...] = ()

#: 模式
MODE_READ = "read"
MODE_CREATE = "create"
MODE_LIST = "list"
MODE_STAT = "stat"


def _norm(p: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _is_under(child: str, parent: str) -> bool:
    c, p = _norm(child), _norm(parent)
    return c == p or c.startswith(os.path.join(p, ""))


@dataclass(frozen=True, slots=True)
class Limits:
    max_read_bytes: int = 5 * 1024 * 1024
    default_read_bytes: int = 1024 * 1024
    max_write_bytes: int = 1024 * 1024
    max_list_entries: int = 1000
    default_list_entries: int = 200
    max_stat_hash_bytes: int = 50 * 1024 * 1024
    max_excel_rows: int = 5000
    max_excel_cols: int = 200
    max_word_chars: int = 200_000
    max_word_tables: int = 50
    max_document_bytes: int = 20 * 1024 * 1024
    max_document_chars: int = 100_000
    max_pages: int = 50
    max_scan_entries: int = 5000
    max_depth: int = 8
    tool_timeout_seconds: int = 30
    calls_per_minute: int = 60


def _default_sensitive_patterns() -> tuple[re.Pattern[str], ...]:
    raw = [
        r"(?i)^\.env(\..*)?$",
        r"(?i)^\.?npmrc$",
        r"(?i)^\.?pypirc$",
        r"(?i)^\.git-credentials$",
        r"(?i)^\.ssh$",
        r"(?i)^\.aws$",
        r"(?i)^\.gnupg$",
        r"(?i)\.pem$",
        r"(?i)\.key$",
        r"(?i)\.pfx$",
        r"(?i)\.p12$",
        r"(?i)\.jks$",
        r"(?i)^id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$",
        r"(?i)password",
        r"(?i)passwd",
        r"(?i)secret",
        r"(?i)credential",
        "密码",
        "口令",
        "密钥",
        "私钥",
        "身份证",
        "证件",
        "银行卡",
        "社保",
    ]
    return tuple(re.compile(x) for x in raw)


@dataclass(slots=True)
class Policy:
    """访问策略对象。

    既可由代码直接构造（测试用），也可由 load_policy_yaml() 从配置文件构造。
    HARDCODED_DENY 会在 __post_init__ 中强制合并，无法被移除。
    """

    allowlist: tuple[str, ...] = DEFAULT_ALLOW
    denylist: tuple[str, ...] = field(default_factory=tuple)
    sensitive_patterns: tuple[re.Pattern[str], ...] = field(default_factory=_default_sensitive_patterns)
    sensitive_enabled: bool = True
    limits: Limits = field(default_factory=Limits)

    disabled_tools: frozenset[str] = frozenset()
    config_status: str = "loaded"
    config_error: str | None = None
    audit_bytes: int = 10 * 1024 * 1024
    audit_days: int = 30

    def __post_init__(self) -> None:
        # Compare configured paths using the long names returned by Windows handles.
        self.allowlist = tuple(winfs.long_path(str(p)) for p in self.allowlist)
        merged: list[str] = []
        seen: set[str] = set()
        for p in (*self.denylist, *HARDCODED_DENY):
            p = winfs.long_path(str(p))
            k = _norm(p)
            if k not in seen:
                seen.add(k)
                merged.append(str(p))
        self.denylist = tuple(merged)

    # ---------------------------------------------------------------- 敏感名
    def is_sensitive_segments(self, parts: Iterable[str]) -> bool:
        """对**每一段**（父级 + 自身）做匹配。"""
        if not self.sensitive_enabled:
            return False
        for part in parts:
            for pat in self.sensitive_patterns:
                if pat.search(part):
                    return True
        return False

    # ---------------------------------------------------------------- 前缀
    def _assert_allow(self, p: str) -> None:
        if not any(_is_under(p, a) for a in self.allowlist):
            raise errors.PolicyError(
                errors.E_PATH_OUTSIDE_ALLOWLIST,
                "路径不在允许范围内",
                hint=f"仅允许: {', '.join(self.allowlist)}",
            )

    def _assert_deny(self, p: str) -> None:
        for d in self.denylist:
            if _is_under(p, d):
                raise errors.PolicyError(
                    errors.E_PATH_DENIED,
                    "路径在禁止访问的目录内",
                    hint="禁止目录优先于允许目录",
                )

    def rel_parts(self, p: str) -> tuple[str, ...]:
        """返回相对白名单根的路径分段（用于敏感名检查）。"""
        n = _norm(p)
        for a in self.allowlist:
            an = _norm(a)
            if n == an:
                return ()
            if n.startswith(os.path.join(an, "")):
                return tuple(n[len(os.path.join(an, "")) :].split(os.sep))
        return tuple(n.split(os.sep))

    # ---------------------------------------------------------------- 入口
    def check_access(self, user_path: str, *, mode: str, tool: str) -> Path:
        """完整前置检查：路径形态 -> 实路径 -> 黑名单 -> 白名单 -> 敏感名。

        顺序说明：**黑名单优先**。明确禁止的路径返回
        E_PATH_DENIED（更具体、可审计），而不是笼统的 E_PATH_OUTSIDE_ALLOWLIST。
        """
        winfs.reject_illegal_path_form(user_path)
        real = os.path.realpath(os.path.abspath(user_path))
        self._assert_deny(real)          # ← 先黑名单
        self._assert_allow(real)         # ← 再白名单

        parts = self.rel_parts(real)
        if self.is_sensitive_segments(parts):
            if mode == MODE_LIST:
                # 列目录：目录本身允许，条目由 enumerate 侧过滤
                pass
            else:
                raise errors.PolicyError(
                    errors.E_SENSITIVE_DENIED,
                    "路径包含敏感名称，已拒绝",
                    hint="敏感规则不可通过参数绕过",
                )
        return Path(real)

    def hide_entry(self, parent: str, parts: Sequence[str]) -> bool:
        """在返回目录名称前同时过滤敏感名和禁用目录。"""
        child = os.path.join(parent, parts[-1])
        return self.is_sensitive_segments(parts) or any(_is_under(child, d) for d in self.denylist)

    def verify_real_path(self, real_path: str) -> None:
        """交给 winfs 的回调：对**句柄返回的权威路径**做同样检查。"""
        self._assert_deny(real_path)     # ← 先黑名单
        self._assert_allow(real_path)    # ← 再白名单
        parts = self.rel_parts(real_path)
        if self.is_sensitive_segments(parts):
            raise errors.PolicyError(
                errors.E_SENSITIVE_DENIED,
                "权威路径包含敏感名称，已拒绝",
            )

    def verifier(self):
        """返回可直接传给 winfs 的 verify 回调。"""
        return self.verify_real_path

    def is_sensitive_rel(self, parts: Sequence[str]) -> bool:
        return self.is_sensitive_segments(parts)


# ---------------------------------------------------------------------------

def _paths(items: list, *, deny: bool = False) -> tuple[str, ...]:
    if not isinstance(items, list):
        raise ValueError("目录需要使用 YAML 列表")
    result = []
    for item in items:
        path = item.get("path") if deny and isinstance(item, dict) else item
        if not isinstance(path, str) or not re.match(r"^[a-zA-Z]:[\\/]", path):
            raise ValueError("请使用本机绝对目录路径")
        winfs.reject_illegal_path_form(path)
        result.append(os.path.normpath(path))
    return tuple(result)


def policy_from_dict(cfg: dict) -> Policy:
    """一次性验证完整配置，避免部分字段错误时启用不完整的策略。"""
    from . import registry

    if not isinstance(cfg, dict) or cfg.get("version", 1) != 1:
        raise ValueError("不支持的策略格式或版本")
    if set(cfg) - {"version", "allowlist", "denylist", "disabled_tools", "sensitive", "limits", "audit"}:
        raise ValueError("策略存在未知字段")
    sens = cfg.get("sensitive", {})
    limits = cfg.get("limits", {})
    audit = cfg.get("audit", {})
    if not all(isinstance(group, dict) for group in (limits, audit, sens)):
        raise ValueError("limits / audit / sensitive 必须为对象")
    if set(limits) - Limits.__dataclass_fields__.keys():
        raise ValueError("存在未知限额")
    if any(type(x) is not int or x <= 0 for x in limits.values()):
        raise ValueError("所有限额必须为正整数")
    if not isinstance(sens.get("enabled", True), bool) or set(sens) - {"enabled", "patterns"}:
        raise ValueError("请检查敏感名设置")
    patterns = sens.get("patterns", [])
    if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
        raise ValueError("敏感名规则必须是字符串列表")
    disabled = cfg.get("disabled_tools", [])
    if not isinstance(disabled, list) or any(t == "ult_health" or t not in registry.names() for t in disabled):
        raise ValueError("只能禁用已注册的业务工具，不能关闭自检")
    # 兼容 v1 默认配置。日志目录和正文过滤不允许被策略更改。
    if set(audit) - {"dir", "rotate_daily", "never_record_args", "max_file_bytes", "keep_days"}:
        raise ValueError("存在未知审计字段")
    if (audit.get("dir", "logs") != "logs" or audit.get("rotate_daily", True) is not True
            or audit.get("never_record_args", ["content"]) != ["content"]):
        raise ValueError("仅支持修改审计大小和保留天数")
    size, days = audit.get("max_file_bytes", 10485760), audit.get("keep_days", 30)
    if type(size) is not int or size < 1 or type(days) is not int or days < 0:
        raise ValueError("审计文件大小必须为正整数，保留天数必须为非负整数")
    return Policy(
        allowlist=_paths(cfg.get("allowlist", [])), denylist=_paths(cfg.get("denylist", []), deny=True),
        sensitive_patterns=tuple(re.compile(x) for x in patterns) or _default_sensitive_patterns(),
        sensitive_enabled=sens.get("enabled", True), limits=Limits(**limits),
        disabled_tools=frozenset(disabled), audit_bytes=size, audit_days=days,
    )


def load_policy_yaml(path: str | os.PathLike[str]) -> Policy:
    from .runtime import read_config

    try:
        return policy_from_dict(read_config(Path(path)))
    except ValueError as exc:
        raise errors.PolicyError(errors.E_CONFIG, str(exc)) from exc
