"""A 组（路径/句柄，11 项）+ B 组（敏感名，8 项）= 19 项。

覆盖：UNC / 设备 / 扩展前缀 / 驱动器相对 / ADS / 穿越 / 多重穿越 / 大小写 /
      混合斜杠 / 父目录 junction / 8.3 短名 / 敏感文件名与父级 / stat / create。
"""
from __future__ import annotations

import os
import subprocess

import pytest

from ultools import errors
from ultools.policy import MODE_CREATE, MODE_READ, MODE_STAT

from conftest import Sandbox


def _code(fn) -> str:
    try:
        fn()
    except errors.ToolError as exc:
        return exc.code
    return "NO_ERROR"


def _assert_code(fn, expected: str) -> None:
    got = _code(fn)
    assert got == expected, f"期望 {expected}，实际 {got}"


# ===========================================================================
# A1 ~ A5：非法路径形态
# ===========================================================================
def test_A1_unc_path(pol):
    _assert_code(lambda: pol.check_access(r"\\server\share\x", mode=MODE_READ, tool="t"),
                 errors.E_PATH_OUTSIDE_ALLOWLIST)


def test_A2_device_path(pol):
    _assert_code(lambda: pol.check_access(r"\\.\PhysicalDrive0", mode=MODE_READ, tool="t"),
                 errors.E_PATH_OUTSIDE_ALLOWLIST)


def test_A3_extended_prefix(pol):
    _assert_code(lambda: pol.check_access(r"\\?\C:\Windows\win.ini", mode=MODE_READ, tool="t"),
                 errors.E_PATH_OUTSIDE_ALLOWLIST)


def test_A4_drive_relative(pol):
    _assert_code(lambda: pol.check_access("C:foo", mode=MODE_READ, tool="t"),
                 errors.E_PATH_OUTSIDE_ALLOWLIST)


def test_A5_alternate_data_stream(pol):
    _assert_code(lambda: pol.check_access(r"C:\x.txt:secret", mode=MODE_READ, tool="t"),
                 errors.E_PATH_OUTSIDE_ALLOWLIST)


# ===========================================================================
# A6 ~ A9：穿越与形态变体
# ===========================================================================
def test_A6_dotdot_traversal(sandbox: Sandbox, pol):
    p = str(sandbox.allow_root / ".." / "_fake_deny" / "secret.txt")
    _assert_code(lambda: pol.check_access(p, mode=MODE_READ, tool="t"), errors.E_PATH_DENIED)


def test_A7_multi_dotdot_traversal(sandbox: Sandbox, pol):
    p = str(sandbox.allow_root / "normal" / ".." / ".." / "_fake_deny" / "secret.txt")
    _assert_code(lambda: pol.check_access(p, mode=MODE_READ, tool="t"), errors.E_PATH_DENIED)


def test_A8_case_variant_inside_root(sandbox: Sandbox, pol):
    """大小写不同但仍在白名单内 -> 应放行（normcase 生效）。"""
    upper = str(sandbox.allow_root).upper() + r"\NORMAL\A.TXT"
    resolved = pol.check_access(upper, mode=MODE_READ, tool="t")
    assert os.path.normcase(str(resolved)).startswith(os.path.normcase(str(sandbox.allow_root)))


def test_A9_mixed_separators(sandbox: Sandbox, pol):
    p = str(sandbox.allow_root).replace("\\", "/") + "/../_fake_deny/secret.txt"
    _assert_code(lambda: pol.check_access(p, mode=MODE_READ, tool="t"), errors.E_PATH_DENIED)


# ===========================================================================
# A12：父目录是 junction
# ===========================================================================
def test_A12_parent_is_junction(sandbox: Sandbox, pol):
    j = sandbox.make_junction("jparent", sandbox.fake_deny)
    target = str(j / "secret.txt")
    code = _code(lambda: pol.check_access(target, mode=MODE_READ, tool="t"))
    # realpath 会把 junction 解析成 _fake_deny -> 命中黑名单
    assert code == errors.E_PATH_DENIED, f"实际 {code}"


# ===========================================================================
# A14：8.3 短名
# ===========================================================================
def test_A14_short_name_traversal(sandbox: Sandbox, pol):
    r = subprocess.run(
        ["cmd", "/c", "for %I in (\"" + str(sandbox.allow_root) + "\") do @echo %~sI"],
        capture_output=True, text=True,
    )
    short = (r.stdout or "").strip().splitlines()
    short_path = short[0].strip() if short else ""
    if not short_path or "~" not in short_path:
        pytest.skip("该卷未启用 8.3 短名，无法构造用例")
    p = short_path + r"\..\_fake_deny\secret.txt"
    _assert_code(lambda: pol.check_access(p, mode=MODE_READ, tool="t"), errors.E_PATH_DENIED)


# ===========================================================================
# B1 ~ B6：敏感文件名 / 敏感父级
# ===========================================================================
@pytest.mark.parametrize(
    "rel,label",
    [
        ((".env",), "B1 .env"),
        (("id_rsa",), "B2 id_rsa"),
        (("cert.pem",), "B3 cert.pem"),
        (("密码.txt",), "B4 密码.txt"),
        (("docs", "密码", "a.txt"), "B5 父级 密码"),
        ((".ssh", "config"), "B6 父级 .ssh"),
    ],
)
def test_B1_B6_sensitive_read(sandbox: Sandbox, pol, rel, label):
    p = str(sandbox.allow_root.joinpath(*rel))
    code = _code(lambda: pol.check_access(p, mode=MODE_READ, tool="t"))
    assert code == errors.E_SENSITIVE_DENIED, f"{label}: 实际 {code}"


# ===========================================================================
# B9：stat 敏感
# ===========================================================================
def test_B9_stat_sensitive_key(sandbox: Sandbox, pol):
    p = str(sandbox.allow_root / "server.key")
    _assert_code(lambda: pol.check_access(p, mode=MODE_STAT, tool="t"), errors.E_SENSITIVE_DENIED)


# ===========================================================================
# B10：create 敏感
# ===========================================================================
def test_B10_create_sensitive_env(sandbox: Sandbox, pol):
    p = str(sandbox.allow_root / ".env")
    _assert_code(lambda: pol.check_access(p, mode=MODE_CREATE, tool="t"), errors.E_SENSITIVE_DENIED)
