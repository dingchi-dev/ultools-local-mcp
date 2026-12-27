"""MCP stdio 协议一致性测试（C 组 8 项）。

设计要点（与 V5.1 一致）：
  - 真子进程 + 真 JSON-RPC 往返，不用 mock
  - 交互式会话用「单线程泵 + queue.get(timeout=)」实现真正超时
    （Windows 管道不支持 select，readline 阻塞会让外层 deadline 失效）
  - M5 是元测试：真的往 stdout 写垃圾，断言检测器能报错
  - M6 是对照组：正常启动时同一检测器必须通过
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

PROJECT = Path(__file__).resolve().parents[1]
PY = sys.executable
CWD = str(PROJECT)
ENV = {**os.environ, "ULTOOLS_CONFIG": str(PROJECT / "config" / "policy.yaml"), "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(PROJECT / "src")}

EXPECTED_TOOLS = {
    "ult_health",
    "ult_fs_list",
    "ult_fs_stat",
    "ult_fs_read_text",
    "ult_fs_write_text_new",
    "ult_office_excel_read",
    "ult_office_word_read",
    "ult_fs_search", "ult_fs_tree", "ult_fs_read_chunk", "ult_pdf_read", "ult_office_pptx_read",
}

INIT_PARAMS = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "ultools-contract", "version": "0"},
}


# ---------------------------------------------------------------------------
# 协议纯净性检测器（M5/M6 的关键组件）
# ---------------------------------------------------------------------------
def assert_pure_protocol(raw: bytes) -> list[dict]:
    """任何非 JSON-RPC 行都算污染。"""
    text = raw.decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    assert lines, "stdout 无任何输出"
    out: list[dict] = []
    for ln in lines:
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"stdout 出现非 JSON 内容: {ln[:160]!r}") from exc
        assert obj.get("jsonrpc") == "2.0", f"非协议帧: {ln[:160]!r}"
        out.append(obj)
    return out


def _init_payload() -> bytes:
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INIT_PARAMS},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    return "".join(json.dumps(m) + "\n" for m in msgs).encode("utf-8")


# ---------------------------------------------------------------------------
# 交互式会话：线程泵 + queue 超时（真正有效的超时实现）
# ---------------------------------------------------------------------------
class McpSession:
    def __init__(self, timeout: float = 25.0, env_extra: dict | None = None, launcher: list[str] | None = None):
        self.timeout = timeout
        cmd = launcher or [PY, "-m", "ultools.mcp_server"]
        self.p = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=CWD,
            env={**ENV, **(env_extra or {})},
        )
        self._q: queue.Queue[bytes | None] = queue.Queue()
        self.transcript = bytearray()
        self._id = 0
        self._t = threading.Thread(target=self._pump, daemon=True)
        self._t.start()

    def _pump(self) -> None:
        try:
            while True:
                line = self.p.stdout.readline()
                if not line:
                    break
                self.transcript.extend(line)
                self._q.put(line)
        except Exception:  # noqa: BLE001
            pass
        finally:
            self._q.put(None)

    def _read_line(self, deadline: float) -> bytes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("预算耗尽")
        try:
            item = self._q.get(timeout=remaining)
        except queue.Empty as exc:
            raise TimeoutError(f"等待响应超时（{self.timeout}s）") from exc
        if item is None:
            raise RuntimeError(f"服务端关闭了 stdout（exit={self.p.poll()}）")
        return item

    def request(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        rid = self._id
        msg = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        self.p.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.p.stdin.flush()
        deadline = time.monotonic() + self.timeout
        while True:
            raw = self._read_line(deadline)
            obj = json.loads(raw)
            assert obj.get("jsonrpc") == "2.0", f"stdout 污染: {raw[:120]!r}"
            if obj.get("id") == rid:
                return obj

    def notify(self, method: str, params: dict | None = None) -> None:
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        self.p.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.p.stdin.flush()

    def close(self) -> None:
        try:
            self.p.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(timeout=5)
        self._t.join(timeout=5)
        assert not self._t.is_alive(), "服务退出后仍未读完 stdout"

    def __enter__(self) -> "McpSession":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _is_tool_error(result: dict) -> bool:
    """工具失败以 {ok:false} 形式返回在 result.content 里（非协议错误）。"""
    content = result.get("result", {}).get("content") or []
    for item in content:
        if item.get("type") == "text":
            try:
                payload = json.loads(item["text"])
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and payload.get("ok") is False:
                return True
    return False


def _tool_payload(result: dict) -> dict:
    content = result.get("result", {}).get("content") or []
    for item in content:
        if item.get("type") == "text":
            try:
                return json.loads(item["text"])
            except json.JSONDecodeError:
                continue
    return {}


def _call(name: str, args: dict) -> dict:
    return {"name": name, "arguments": args}


# ===========================================================================
# C1 (M1)  tools/list 返回 12 个工具
# ===========================================================================
def test_C1_tools_list_has_twelve_tools():
    with McpSession() as s:
        s.request("initialize", INIT_PARAMS)
        s.notify("notifications/initialized")
        resp = s.request("tools/list", {})
    tools = resp["result"]["tools"]
    names = {t["name"] for t in tools}
    assert len(tools) == 12, f"期望 12 个工具，实际 {len(tools)}: {sorted(names)}"
    assert names == EXPECTED_TOOLS, f"工具集合不符: 多 {names - EXPECTED_TOOLS}, 少 {EXPECTED_TOOLS - names}"
    for t in tools:
        assert t.get("description"), f"工具 {t['name']} 缺少描述"


# ===========================================================================
# C2 (M2)  正常调用 ult_health
# ===========================================================================
def test_C2_call_health_ok():
    with McpSession() as s:
        s.request("initialize", INIT_PARAMS)
        s.notify("notifications/initialized")
        resp = s.request("tools/call", _call("ult_health", {}))
    assert "result" in resp, resp
    payload = _tool_payload(resp)
    assert payload.get("ok") is True, payload
    data = payload["data"]
    for key in ("python", "libraries", "external_tools", "policy", "workspace"):
        assert key in data, f"health 缺少字段 {key}"
    assert data["external_tools"]["ffmpeg"]["executed"] is False


# ===========================================================================
# C3 (M3)  同进程：受控异常后服务仍存活
# ===========================================================================
def test_C3_controlled_error_then_still_alive():
    with McpSession() as s:
        s.request("initialize", INIT_PARAMS)
        s.notify("notifications/initialized")

        bad = s.request("tools/call", _call("ult_fs_read_text", {"path": r"C:\Windows\win.ini"}))
        assert _is_tool_error(bad), f"越界路径应返回 ok:false，实际 {bad}"
        err = _tool_payload(bad).get("error", {})
        assert err.get("code") == "E_PATH_OUTSIDE_ALLOWLIST", err

        good = s.request("tools/call", _call("ult_health", {}))
        assert not _is_tool_error(good), f"异常后服务应仍可调用，实际 {good}"
        assert _tool_payload(good).get("ok") is True

        assert s.p.poll() is None, f"异常后进程已退出，exit={s.p.poll()}"


# ===========================================================================
# C4 (M3b) 超时机制自证：静默对端必须触发 TimeoutError
# ===========================================================================
SILENT_STUB = r"""
import sys, time
# 只读 stdin、绝不回包，模拟卡死的服务端
for _ in sys.stdin:
    pass
time.sleep(120)
"""


def test_C4_timeout_is_real(tmp_path):
    stub = tmp_path / "silent_stub.py"
    stub.write_text(SILENT_STUB, encoding="utf-8")

    with McpSession(timeout=2.0, launcher=[PY, str(stub)]) as s:
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            s.request("initialize", INIT_PARAMS)
        elapsed = time.monotonic() - started

    # 超时应在设定值附近触发，而不是无限阻塞
    assert 1.0 <= elapsed <= 10.0, f"超时耗时异常: {elapsed:.2f}s"


# ===========================================================================
# C5 (M4)  DEBUG 日志不污染 stdout
# ===========================================================================
def test_C5_debug_logging_does_not_pollute_stdout():
    with McpSession(env_extra={"ULTOOLS_LOG_LEVEL": "DEBUG"}) as s:
        s.request("initialize", INIT_PARAMS)
        s.notify("notifications/initialized")
        resp = s.request("tools/call", _call("ult_health", {}))
    assert _tool_payload(resp).get("ok") is True

    err = s.p.stderr.read().decode("utf-8", "replace") if s.p.stderr else ""
    # 必须是我们自己的 logger 产生的日志，而不是"stderr 恰好非空"
    assert "ultools" in err, f"stderr 未见 ultools 日志: {err[:300]!r}"


# ===========================================================================
# C6 (M5)  元测试：真向 stdout 注入垃圾，检测器必须报错
# ===========================================================================
def test_C6_pollution_is_detected(tmp_path):
    launcher = tmp_path / "polluter.py"
    launcher.write_text(
        "import sys\n"
        "sys.stdout.write('INTENTIONAL_POLLUTION\\n')\n"
        "sys.stdout.flush()\n"
        "from ultools.mcp_server import main\n"
        "raise SystemExit(main())\n",
        encoding="utf-8",
    )
    p = subprocess.Popen(
        [PY, str(launcher)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=CWD, env=ENV,
    )
    out, _ = p.communicate(_init_payload(), timeout=60)

    assert b"INTENTIONAL_POLLUTION" in out, "注入未生效，测试本身无效"
    with pytest.raises((AssertionError, json.JSONDecodeError)):
        assert_pure_protocol(out)


# ===========================================================================
# C7 (M6)  对照组：正常启动时检测器必须通过
# ===========================================================================
def test_C7_clean_server_passes_check():
    # communicate() 写完就关闭 stdin，服务可能在发回第二帧之前收到 EOF。
    # 按客户端实际顺序等待两次响应，退出后再检查包括尾部在内的全部输出。
    with McpSession() as s:
        first = s.request("initialize", INIT_PARAMS)
        s.notify("notifications/initialized")
        second = s.request("tools/list")
    assert s.p.returncode == 0
    frames = assert_pure_protocol(bytes(s.transcript))
    assert len(frames) >= 2, f"协议帧过少: {len(frames)}"
    assert first in frames and first["result"]["serverInfo"]["name"] == "ultools"
    assert second in frames and {t["name"] for t in second["result"]["tools"]} == EXPECTED_TOOLS


def test_C8_mcp_allowed_round_trip_with_one_tool_disabled(tmp_path):
    import yaml

    root = tmp_path / "课程文件"
    root.mkdir()
    file = root / "复习.txt"
    file.write_bytes("高数学习笔记".encode("utf8"))
    config = tmp_path / "policy.yaml"
    config.write_text(yaml.safe_dump({
        "allowlist": [str(root)], "disabled_tools": ["ult_fs_write_text_new"],
    }), encoding="utf8")
    with McpSession(env_extra={"ULTOOLS_CONFIG": str(config)}) as s:
        s.request("initialize", INIT_PARAMS)
        s.notify("notifications/initialized")
        tools = s.request("tools/list", {})["result"]["tools"]
        assert {t["name"] for t in tools} == EXPECTED_TOOLS - {"ult_fs_write_text_new"}
        for name, args, key, expected in [
            ("ult_fs_search", {"path": str(root), "extension": "txt"}, "count", 1),
            ("ult_fs_tree", {"path": str(root)}, "count", 1),
            ("ult_fs_read_chunk", {"path": str(file), "max_bytes": 7}, "content", "高数"),
        ]:
            payload = _tool_payload(s.request("tools/call", _call(name, args)))
            assert payload["ok"], payload
            assert payload["data"][key] == expected
