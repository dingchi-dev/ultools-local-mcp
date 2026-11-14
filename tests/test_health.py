"""D 组（1 项）：D5 异常响应不含堆栈，仅返回结构化错误码。

放在本文件是因为它验证"工具层的异常处理边界"，与 health 的自检语义相邻。
"""
from __future__ import annotations

import json

from ultools import errors, registry

from conftest import Sandbox


def test_D5_error_response_has_no_traceback(sandbox: Sandbox, ctx):
    resp = registry.call("ult_fs_read_text", {"path": r"C:\Windows\win.ini"}, ctx)

    assert resp["ok"] is False
    err = resp["error"]
    assert err["code"] == errors.E_PATH_OUTSIDE_ALLOWLIST
    blob = json.dumps(resp, ensure_ascii=False)

    # 不得泄露堆栈或内部文件路径
    for forbidden in ("Traceback", "File \"", ".py\", line", "site-packages", "winfs.py"):
        assert forbidden not in blob, f"响应中出现了内部细节: {forbidden!r}"

    # 只应有 code / message / 可选 hint
    assert set(err.keys()) <= {"code", "message", "hint"}, err.keys()
