"""Headless tests for the desktop policy editor and its local MCP check."""
from __future__ import annotations

import asyncio
import json
import tomllib
from pathlib import Path

import pytest

from ultools import __version__, registry, runtime
from ultools.desktop_model import ChangedOnDisk, Draft, probe_server, recent_activity, snippet


def test_edit_round_trip_and_conflict(tmp_path, monkeypatch):
    cfg_path = tmp_path / "桌面.yaml"
    monkeypatch.setenv("ULTOOLS_CONFIG", str(cfg_path))
    cfg = {
        "version": 1, "allowlist": [], "denylist": [
            {"path": str(tmp_path / "skip"), "reason": "Keep this note"},
        ], "limits": {"max_read_bytes": 2000},
    }
    runtime.save_config(cfg)
    editor = Draft(runtime.read_config())
    assert editor.add("allowlist", str(tmp_path))
    assert not editor.add("allowlist", str(tmp_path).upper())
    assert editor.folders("denylist") == [str(tmp_path / "skip")]
    editor.toggle("ult_fs_write_text_new")
    assert not editor.enabled("ult_fs_write_text_new")
    assert editor.dirty and runtime.read_config() == cfg
    assert editor.save() == cfg_path
    saved = runtime.read_config()
    assert not editor.dirty
    assert saved["denylist"] == cfg["denylist"]
    assert saved["limits"] == cfg["limits"]
    assert saved["disabled_tools"] == ["ult_fs_write_text_new"]
    editor.remove("allowlist", 0)
    runtime.save_config(cfg)
    with pytest.raises(ChangedOnDisk):
        editor.save()
    assert runtime.read_config() == cfg


def test_health_cannot_be_disabled_and_draft_can_revert():
    editor = Draft({"version": 1})
    for name in ("ult_health", "nonexistent"):
        with pytest.raises(ValueError):
            editor.toggle(name)
    editor.toggle("ult_fs_list")
    editor.toggle("ult_fs_list")
    assert not editor.dirty


def test_client_snippets_keep_exact_paths():
    params = {"command": r"D:\测试 files\python.exe", "args": ["-m", "ultools.mcp_server"],
              "env": {"ULTOOLS_CONFIG": r"D:\用户目录\config.yaml", "PYTHONUTF8": "1"}}
    assert json.loads(snippet(params, "JSON"))["mcpServers"]["ultools"] == params
    assert json.loads(snippet(params, "VS Code"))["servers"]["ultools"] == {"type": "stdio", **params}
    assert tomllib.loads(snippet(params, "Codex"))["mcp_servers"]["ultools"] == params


def test_log_reader_only_shows_selected_fields(tmp_path):
    bad = {"ts": "2026-11-10T15:30:48.000+08:00", "ok": False, "tool": "ult_fs_list",
           "client": "cli", "error_code": "E_PATH_DENIED", "duration_ms": 4, "content": "DO_NOT_SHOW"}
    log = tmp_path / "audit-2026-11-10-153050.jsonl"
    log.write_text("[]\n" + json.dumps(bad) + "\n" + json.dumps(
        {**bad, "tool": "ult_health", "ok": True, "client": "DO_NOT_SHOW"}
    ) + "\n{\"partial", encoding="utf-8")
    (tmp_path / "notes.jsonl").write_text(json.dumps(bad), encoding="utf-8")
    rows = recent_activity(tmp_path)
    assert len(rows) == 2
    assert "DO_NOT_SHOW" not in repr(rows)
    assert rows[0].tool == "ult_health" and rows[1].code == "E_PATH_DENIED"
    assert recent_activity(tmp_path, 1) == rows[:1]


def test_stdio_probe(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ULTOOLS_CONFIG", str(tmp_path / "ui-test.yaml"))
    runtime.save_config({"version": 1, "allowlist": []})
    params = runtime.client_config()
    # Exercise source checkouts in addition to a normal editable installation.
    params["env"]["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    result = asyncio.run(probe_server(params))
    assert result.configured
    assert not result.workspace_ready
    assert result.version == __version__
    assert not result.missing
    assert result.tools == len(registry.names())


def test_probe_honours_saved_policy(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ULTOOLS_CONFIG", str(tmp_path / "ui.yaml"))
    runtime.save_config({"allowlist": [str(tmp_path)], "disabled_tools": ["ult_fs_write_text_new"]})
    params = runtime.client_config()
    params["env"]["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    result = asyncio.run(probe_server(params))
    assert result.configured and result.workspace_ready
    assert result.tools == len(registry.names()) - 1
