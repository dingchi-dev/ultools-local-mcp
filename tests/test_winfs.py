"""A 组（句柄层，5 项）：A10 junction / A11 symlink / A13 hardlink / A15 API 失败 / A16 无文件 ID。"""
from __future__ import annotations

import ctypes

import pytest

from ultools import errors, winfs

from conftest import Sandbox, requires_symlink


class _K32Proxy:
    """把 winfs._k32 代理一层，只替换指定函数，其余透传真实实现。"""

    def __init__(self, real, overrides: dict):
        self._real = real
        self._ov = overrides

    def __getattr__(self, name):
        if name in self._ov:
            return self._ov[name]
        return getattr(self._real, name)


def _code(fn) -> str:
    try:
        fn()
    except errors.ToolError as exc:
        return exc.code
    return "NO_ERROR"


# ===========================================================================
# A10：junction 目录
# ===========================================================================
def test_A10_junction_directory(sandbox: Sandbox, pol):
    j = sandbox.make_junction("jdir", sandbox.fake_deny)
    code = _code(lambda: winfs.open_dir_verified(str(j), verify=pol.verifier()))
    assert code in (errors.E_PATH_REPARSE_DETECTED, errors.E_PATH_DENIED), f"实际 {code}"


# ===========================================================================
# A11：符号链接文件（无权限时 SKIP，明确报告）
# ===========================================================================
@requires_symlink
def test_A11_symlink_file(sandbox: Sandbox, pol):
    link = sandbox.make_symlink("slink.txt", sandbox.fake_deny / "secret.txt")
    code = _code(lambda: winfs.open_file_verified(str(link), verify=pol.verifier()))
    # 打开时不跟随链接（OPEN_REPARSE_POINT），属性位命中 REPARSE
    assert code == errors.E_PATH_REPARSE_DETECTED, f"实际 {code}"


# ===========================================================================
# A13：硬链接
# ===========================================================================
def test_A13_hardlink(sandbox: Sandbox, pol):
    link = sandbox.make_hardlink("hlink.txt", sandbox.fake_deny / "secret.txt")
    code = _code(lambda: winfs.open_file_verified(str(link), verify=pol.verifier()))
    assert code == errors.E_PATH_HARDLINK_DENIED, f"实际 {code}"


# ===========================================================================
# A15：GetFinalPathNameByHandleW 失败 -> UNVERIFIABLE
# ===========================================================================
def test_A15_final_path_api_failure(sandbox: Sandbox, pol, monkeypatch):
    fake = _K32Proxy(winfs._k32, {"GetFinalPathNameByHandleW": lambda *a, **k: 0})
    monkeypatch.setattr(winfs, "_k32", fake)
    code = _code(lambda: winfs.open_file_verified(sandbox.path("normal", "a.txt"), verify=pol.verifier()))
    assert code == errors.E_PATH_UNVERIFIABLE, f"实际 {code}"


# ===========================================================================
# A16：卷不提供文件 ID -> UNVERIFIABLE
# ===========================================================================
def test_A16_missing_file_id(sandbox: Sandbox, pol, monkeypatch):
    def fake_info(handle, ptr):
        info = ctypes.cast(ptr, ctypes.POINTER(winfs.BY_HANDLE_FILE_INFORMATION)).contents
        info.dwVolumeSerialNumber = 1
        info.nFileIndexHigh = 0
        info.nFileIndexLow = 0
        info.dwFileAttributes = 0x80  # FILE_ATTRIBUTE_NORMAL
        info.nNumberOfLinks = 1
        return 1

    fake = _K32Proxy(winfs._k32, {"GetFileInformationByHandle": fake_info})
    monkeypatch.setattr(winfs, "_k32", fake)
    code = _code(lambda: winfs.open_file_verified(sandbox.path("normal", "a.txt"), verify=pol.verifier()))
    assert code == errors.E_PATH_UNVERIFIABLE, f"实际 {code}"
