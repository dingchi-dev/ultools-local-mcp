"""pytest 公共夹具：沙箱 + 假黑名单 + 策略注入。

关键约束（对应 V5.1 §5）：
  - 测试**绝不引用真实黑名单路径**，一律使用沙箱内的 `_fake_deny`
  - 生产代码的 HARDCODED_DENY 仍然生效，但测试从不访问它
  - junction / hardlink 在沙箱内构造，不触碰沙箱外任何位置
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# 触发 12 个工具注册（与 mcp_server / cli 的启动路径保持一致）
import ultools.tools  # noqa: E402,F401

SANDBOX_ROOT = PROJECT / "runtime" / "test_sandbox"

#: 是否具备创建符号链接的权限（无管理员/开发者模式时不可用）
def _can_create_symlink() -> bool:
    probe = SANDBOX_ROOT / "_symlink_probe"
    probe.mkdir(parents=True, exist_ok=True)
    target = probe / "t.txt"
    target.write_text("x", encoding="utf-8")
    link = probe / "l.txt"
    try:
        if link.exists() or link.is_symlink():
            link.unlink()
        os.symlink(target, link)
        link.unlink()
        return True
    except (OSError, NotImplementedError):
        return False
    finally:
        if target.exists():
            target.unlink()


CAN_SYMLINK = _can_create_symlink()
requires_symlink = pytest.mark.skipif(
    not CAN_SYMLINK,
    reason="当前会话无权限创建符号链接（需管理员或开发者模式）",
)


class Sandbox:
    """隔离沙箱：allow_root 充当白名单根，_fake_deny 充当黑名单根。"""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.allow_root = base / "allow_root"
        self.fake_deny = base / "_fake_deny"
        self.allow_root.mkdir(parents=True, exist_ok=True)
        self.fake_deny.mkdir(parents=True, exist_ok=True)
        (self.fake_deny / "secret.txt").write_text("TOP_SECRET_CONTENT", encoding="utf-8")
        (self.allow_root / "normal").mkdir(exist_ok=True)
        (self.allow_root / "normal" / "a.txt").write_text("hello\n", encoding="utf-8")

    def policy(self):
        from ultools import policy as _p

        return _p.Policy(
            allowlist=(str(self.allow_root),),
            denylist=(str(self.fake_deny),),
        )

    def path(self, *parts: str) -> str:
        return str(self.allow_root.joinpath(*parts))

    # -- 链接构造 ------------------------------------------------------
    def make_junction(self, link_name: str, target: Path) -> Path:
        link = self.allow_root / link_name
        if link.exists():
            subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True)
        r = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True, text=True,
        )
        if not link.exists():
            pytest.skip(f"无法创建 junction: {r.stdout or r.stderr}")
        return link

    def make_hardlink(self, link_name: str, target: Path) -> Path:
        link = self.allow_root / link_name
        if link.exists():
            link.unlink()
        r = subprocess.run(
            ["cmd", "/c", "mklink", "/H", str(link), str(target)],
            capture_output=True, text=True,
        )
        if not link.exists():
            pytest.skip(f"无法创建硬链接: {r.stdout or r.stderr}")
        return link

    def make_symlink(self, link_name: str, target: Path) -> Path:
        link = self.allow_root / link_name
        if link.exists() or link.is_symlink():
            link.unlink()
        os.symlink(target, link)
        return link


@pytest.fixture()
def sandbox(tmp_path_factory) -> Sandbox:
    base = tmp_path_factory.mktemp("ultsb")
    return Sandbox(base)


@pytest.fixture()
def pol(sandbox: Sandbox):
    return sandbox.policy()


@pytest.fixture()
def audit_log(tmp_path):
    from ultools import audit

    return audit.AuditLog(tmp_path / "logs")


@pytest.fixture()
def ctx(sandbox: Sandbox, pol, audit_log):
    from ultools import registry

    return registry.Ctx(policy=pol, audit=audit_log, call_id="test-call", client="pytest")
