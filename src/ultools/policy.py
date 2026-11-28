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
    return c == p or c.startswith(p + os.sep)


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

    def __post_init__(self) -> None:
        merged: list[str] = []
        seen: set[str] = set()
        for p in (*self.denylist, *HARDCODED_DENY):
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
                    "该路径被永久禁止访问",
                    hint="此限制不受配置影响",
                )

    def rel_parts(self, p: str) -> tuple[str, ...]:
        """返回相对白名单根的路径分段（用于敏感名检查）。"""
        n = _norm(p)
        for a in self.allowlist:
            an = _norm(a)
            if n == an:
                return ()
            if n.startswith(an + os.sep):
                return tuple(n[len(an) + 1 :].split(os.sep))
        return tuple(n.split(os.sep))

    # ---------------------------------------------------------------- 入口
    def check_access(self, user_path: str, *, mode: str, tool: str) -> Path:
        """完整前置检查：路径形态 -> 实路径 -> 黑名单 -> 白名单 -> 敏感名。

        顺序说明：**黑名单优先**。这样 `E:\\文章` 这类明确禁止的路径返回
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
# YAML 加载（**需要 PyYAML**）
# ---------------------------------------------------------------------------
def load_policy_yaml(path: str | os.PathLike[str]) -> Policy:
    """从 policy.yaml 构造 Policy。

    ⚠️ 依赖 PyYAML。未安装时抛 PolicyError(E_DEPENDENCY_MISSING)，
       不会回退到"静默使用默认策略"（避免配置失效而无人察觉）。
    """
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - 依赖安装前必然走这里
        raise errors.PolicyError(
            errors.E_DEPENDENCY_MISSING,
            "加载 YAML 配置需要 PyYAML，当前环境未安装",
            hint="请安装 pyyaml==6.0.3 后重试",
        ) from exc

    with open(path, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}

    allow = tuple(cfg.get("allowlist") or DEFAULT_ALLOW)
    deny = tuple(
        (item["path"] if isinstance(item, dict) else str(item))
        for item in (cfg.get("denylist") or [])
    )

    sens = cfg.get("sensitive") or {}
    patterns = (
        tuple(re.compile(p) for p in sens.get("patterns", []))
        if sens.get("patterns")
        else _default_sensitive_patterns()
    )

    lim_cfg = cfg.get("limits") or {}
    limits = Limits(**{k: v for k, v in lim_cfg.items() if k in Limits.__dataclass_fields__})

    return Policy(
        allowlist=allow,
        denylist=deny,
        sensitive_patterns=patterns,
        sensitive_enabled=bool(sens.get("enabled", True)),
        limits=limits,
    )
