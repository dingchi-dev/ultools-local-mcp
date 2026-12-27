"""Policy and installation contracts shared by the CLI and MCP."""
from __future__ import annotations

from importlib.metadata import version
import json
from pathlib import Path

import pytest

from ultools import __version__, registry, runtime
from ultools.cli import COMMANDS, main


@pytest.fixture()
def target(monkeypatch, tmp_path):
    path = tmp_path / "my config.yaml"
    monkeypatch.setenv("ULTOOLS_CONFIG", str(path))
    return path


def test_versions_and_tools():
    assert __version__ == version("ultools")
    assert set(COMMANDS.values()) == set(registry.names())
    assert len(registry.names()) == 12


@pytest.mark.parametrize("bad", [
    {"allowlist": "not a list"}, {"allowlist": ["relative"]}, {"allow_list": []},
    {"limits": {"max_word_chars": 0}}, {"sensitive": {"patterns": ["["]}},
    {"limits": {"max_read_bytes": True}}, {"limits": {"typo": 3}},
    {"disabled_tools": ["ult_health"]}, {"disabled_tools": ["unknown_name"]},
    {"audit": {"keep_days": -1}},
])
def test_invalid_edits_leave_existing_policy_untouched(target, bad):
    runtime.save_config({"version": 1, "allowlist": []})
    saved = target.read_bytes()
    with pytest.raises(ValueError):
        runtime.save_config(bad)
    assert target.read_bytes() == saved


def test_absent_and_invalid_policies_reported_not_loaded(target, ctx, sandbox):
    for content, expected in ((None, "missing"), ("x: [", "invalid"), ("", "invalid")):
        if content is not None:
            target.write_text(content, encoding="utf8")
        ctx.policy = runtime.load_policy()
        assert ctx.policy.config_status == expected
        health = registry.call("ult_health", {}, ctx)
        assert not health["data"]["policy"]["loaded"]
        denied = registry.call("ult_fs_list", {"path": str(sandbox.allow_root)}, ctx)
        assert denied["error"]["code"] == "E_CONFIG"


def test_cli_initialization_and_disabled_policy(target, tmp_path, capsys):
    root = tmp_path / "资料"
    root.mkdir()
    assert main(["init", "--workspace", str(root)]) == 0
    assert main(["init", "--workspace", str(tmp_path)]) == 1
    cfg = runtime.read_config()
    assert cfg["allowlist"] == [str(root.resolve())]
    cfg["disabled_tools"] = ["ult_fs_write_text_new"]
    runtime.save_config(cfg)
    capsys.readouterr()
    dst = root / "new.txt"
    assert main(["write", str(dst), "--content", "hello", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "E_TOOL_DISABLED"
    assert not dst.exists()
    assert main(["client"]) == 0
    item = json.loads(capsys.readouterr().out)["mcpServers"]["ultools"]
    assert Path(item["env"]["ULTOOLS_CONFIG"]) == target
    assert item["args"] == ["-m", "ultools.mcp_server"]


def test_non_default_sizes_and_audit_policy(target, sandbox, ctx):
    runtime.save_config({
        "allowlist": [str(sandbox.allow_root)],
        "audit": {"keep_days": 7, "max_file_bytes": 512},
        "limits": {"default_read_bytes": 1, "max_read_bytes": 5},
    })
    ctx.policy = runtime.load_policy()
    assert runtime.audit_log(ctx.policy).keep_days == 7
    assert runtime.audit_log(ctx.policy).max_file_bytes == 512
    sample = sandbox.allow_root / "exact.txt"
    sample.write_bytes(b"hello")
    item = {"path": str(sample)}
    assert registry.call("ult_fs_read_text", item, ctx)["error"]["code"] == "E_TOO_LARGE"
    assert registry.call("ult_fs_read_text", {**item, "max_bytes": 20}, ctx)["ok"]
    sample.write_bytes(b"hello!")
    too_big = registry.call("ult_fs_read_text", {**item, "max_bytes": 20}, ctx)
    assert too_big["error"]["code"] == "E_TOO_LARGE"


def test_short_temp_root_matches_long_windows_paths(monkeypatch, tmp_path):
    from ultools import policy, winfs

    short = r"C:\Users\RUNNER~1"
    expanded = r"C:\Users\runneradmin"

    def get_long(name, buf, size):
        if name != short:
            return 0
        buf.value = expanded
        return len(expanded)

    monkeypatch.setattr(winfs._k32, "GetLongPathNameW", get_long)
    pol = policy.Policy(allowlist=(short,), denylist=(short + r"\private",))
    pol.verify_real_path(expanded + r"\notes.txt")
    assert pol.denylist == (expanded + r"\private",)
    assert winfs.long_path(str(tmp_path)) == str(tmp_path)
