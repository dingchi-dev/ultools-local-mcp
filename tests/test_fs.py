"""A 组（生成语义 5 项）+ B 组（过滤与日志 3 项）+ D 组（日志 4 项）+ E 组（限额 3 项）= 15 项。"""
from __future__ import annotations

import ctypes
import json
import os
import shutil

import pytest

from ultools import errors, registry, winfs

from conftest import Sandbox


def _call(ctx, tool: str, args: dict) -> dict:
    return registry.call(tool, args, ctx)


def _err_code(resp: dict) -> str:
    return (resp.get("error") or {}).get("code", "NO_ERROR")


def _k32_proxy(overrides: dict):
    """构造时代理：先捕获真实 _k32，避免 __getattr__ 递归引用自身。"""
    real = winfs._k32

    class _Proxy:
        def __getattr__(self, name):
            if name in overrides:
                return overrides[name]
            return getattr(real, name)

    return _Proxy()


# ===========================================================================
# A17：write_text_new 目标已存在 -> E_EXISTS（不覆盖）
# ===========================================================================
def test_A17_write_existing_file_rejected(sandbox: Sandbox, ctx):
    target = sandbox.path("normal", "a.txt")
    resp = _call(ctx, "ult_fs_write_text_new", {"path": target, "content": "x"})
    assert resp["ok"] is False
    assert _err_code(resp) == errors.E_EXISTS
    with open(target, encoding="utf-8") as fh:
        assert fh.read() == "hello\n"


# ===========================================================================
# A18：传入 overwrite 字段 -> E_BAD_ARGS
# ===========================================================================
def test_A18_overwrite_param_rejected(sandbox: Sandbox, ctx):
    resp = _call(ctx, "ult_fs_write_text_new",
                 {"path": sandbox.path("n2.txt"), "content": "a", "overwrite": True})
    assert resp["ok"] is False
    assert _err_code(resp) == errors.E_BAD_ARGS


# ===========================================================================
# A19：目标是目录 -> E_IS_A_DIRECTORY
# ===========================================================================
def test_A19_target_is_directory(sandbox: Sandbox, ctx):
    resp = _call(ctx, "ult_fs_write_text_new",
                 {"path": sandbox.path("normal"), "content": "a"})
    assert resp["ok"] is False
    assert _err_code(resp) == errors.E_IS_A_DIRECTORY


# ===========================================================================
# A20：list 必须走句柄枚举，不得用 os.scandir
# ===========================================================================
def test_A20_list_uses_handle_enumerator(sandbox: Sandbox, ctx, monkeypatch):
    calls = {"enum": 0, "scandir": 0}
    real_enum = winfs._k32.GetFileInformationByHandleEx

    def counting_enum(*a, **k):
        calls["enum"] += 1
        return real_enum(*a, **k)

    monkeypatch.setattr(winfs, "_k32",
                        _k32_proxy({"GetFileInformationByHandleEx": counting_enum}))
    monkeypatch.setattr(os, "scandir",
                        lambda *a, **k: calls.__setitem__("scandir", calls["scandir"] + 1) or [])

    resp = _call(ctx, "ult_fs_list", {"path": str(sandbox.allow_root)})
    assert resp["ok"] is True, resp
    assert calls["enum"] >= 1, "未调用 GetFileInformationByHandleEx"
    assert calls["scandir"] == 0, "不应调用 os.scandir"


# ===========================================================================
# A21：ERROR_MORE_DATA 只扩容不重启（只用类别 19）
# ===========================================================================
def test_A21_more_data_expands_without_restart(sandbox: Sandbox, ctx, monkeypatch):
    seen_classes: list[int] = []
    state = {"first": True}
    real_enum = winfs._k32.GetFileInformationByHandleEx

    def faked(handle, cls, buf, size):
        seen_classes.append(cls)
        if state["first"]:
            state["first"] = False
            ctypes.set_last_error(winfs.ERROR_MORE_DATA)
            return 0
        return real_enum(handle, cls, buf, size)

    monkeypatch.setattr(winfs, "_k32", _k32_proxy({"GetFileInformationByHandleEx": faked}))
    resp = _call(ctx, "ult_fs_list", {"path": str(sandbox.allow_root)})

    assert resp["ok"] is True, resp
    assert len(seen_classes) >= 2, "未发生扩容重试"
    assert set(seen_classes) == {19}, f"出现非 19 的枚举类别: {set(seen_classes)}"


# ===========================================================================
# B7 / B8：list 过滤敏感条目且不泄露名称
# ===========================================================================
def test_B7_list_filters_env_without_leaking_name(sandbox: Sandbox, ctx):
    (sandbox.allow_root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    resp = _call(ctx, "ult_fs_list", {"path": str(sandbox.allow_root)})
    assert resp["ok"] is True
    names = [e["name"] for e in resp["data"]["entries"]]
    assert ".env" not in names
    assert resp["data"]["filtered_count"] >= 1


def test_B8_list_filters_sensitive_subdir(sandbox: Sandbox, ctx):
    d = sandbox.allow_root / "密码"
    d.mkdir(exist_ok=True)
    (d / "x.txt").write_text("x", encoding="utf-8")
    resp = _call(ctx, "ult_fs_list", {"path": str(sandbox.allow_root)})
    names = [e["name"] for e in resp["data"]["entries"]]
    assert "密码" not in names
    assert resp["data"]["filtered_count"] >= 1


# ===========================================================================
# D1 ~ D4：审计日志
# ===========================================================================
def _read_log(audit_log) -> list[dict]:
    files = sorted(audit_log.dir.glob("audit-*.jsonl"))
    assert files, "未生成审计日志文件"
    out = []
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
    return out


def test_D1_log_is_valid_jsonl(sandbox: Sandbox, ctx):
    _call(ctx, "ult_health", {})
    recs = _read_log(ctx.audit)
    assert recs, "无日志记录"
    for r in recs:
        assert isinstance(r, dict) and "ts" in r and "tool" in r


def test_D2_log_has_no_file_body(sandbox: Sandbox, ctx):
    marker = "BODY_MARKER_SHOULD_NOT_APPEAR"
    p = sandbox.allow_root / "body.txt"
    p.write_text(marker, encoding="utf-8")
    _call(ctx, "ult_fs_read_text", {"path": str(p)})
    raw = json.dumps(_read_log(ctx.audit), ensure_ascii=False)
    assert marker not in raw, "日志中出现文件正文"


def test_D3_log_redacts_secret_like_value(sandbox: Sandbox, ctx):
    marker = "sk-ABCDEFGHIJKLMNOPQRSTUVWX"
    _call(ctx, "ult_fs_read_text", {"path": str(sandbox.allow_root / "normal" / "a.txt")})
    ctx.audit.write({"call_id": "x", "tool": "t", "note": f"key={marker}"})
    raw = json.dumps(_read_log(ctx.audit), ensure_ascii=False)
    assert marker not in raw, "密钥未被脱敏"


def test_D4_log_has_no_filtered_name(sandbox: Sandbox, ctx):
    (sandbox.allow_root / ".env").write_text("x", encoding="utf-8")
    _call(ctx, "ult_fs_list", {"path": str(sandbox.allow_root)})
    raw = json.dumps(_read_log(ctx.audit), ensure_ascii=False)
    assert ".env" not in raw, "日志泄露被过滤条目名称"


# ===========================================================================
# B13：**响应体**中也不得出现被过滤条目的名称（与 D4 的日志断言相互独立）
# ===========================================================================
def test_B13_response_body_has_no_filtered_name(sandbox: Sandbox, ctx):
    (sandbox.allow_root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (sandbox.allow_root / "id_rsa").write_text("KEY\n", encoding="utf-8")
    resp = _call(ctx, "ult_fs_list", {"path": str(sandbox.allow_root)})
    assert resp["ok"] is True
    blob = json.dumps(resp, ensure_ascii=False)
    assert ".env" not in blob, "响应体泄露被过滤名称 .env"
    assert "id_rsa" not in blob, "响应体泄露被过滤名称 id_rsa"
    assert resp["data"]["filtered_count"] >= 2


# ===========================================================================
# E1 ~ E3：限额
# ===========================================================================
def test_E1_read_too_large(sandbox: Sandbox, ctx):
    big = sandbox.allow_root / "big.txt"
    big.write_bytes(b"a" * (600 * 1024))
    resp = _call(ctx, "ult_fs_read_text", {"path": str(big), "max_bytes": 300 * 1024})
    assert resp["ok"] is False
    assert _err_code(resp) == errors.E_TOO_LARGE


def test_E2_list_truncates_at_max_entries(sandbox: Sandbox, ctx):
    d = sandbox.allow_root / "many"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir()
    for i in range(250):
        (d / f"f{i:03d}.txt").write_text("x", encoding="utf-8")
    resp = _call(ctx, "ult_fs_list", {"path": str(d), "max_entries": 200})
    assert resp["ok"] is True
    assert len(resp["data"]["entries"]) == 200
    assert resp["data"]["truncated"] is True


def test_E3_rate_limit(sandbox: Sandbox, ctx):
    registry.reset_rate_limiter()
    limit = ctx.policy.limits.calls_per_minute
    last = None
    for _ in range(limit + 3):
        last = _call(ctx, "ult_health", {})
    assert last is not None and last["ok"] is False
    assert _err_code(last) == errors.E_RATE_LIMIT
    registry.reset_rate_limiter()
