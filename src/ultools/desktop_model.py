"""UI-independent operations for the local policy editor and stdio test."""

from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from . import registry, runtime
from . import tools as _tools  # noqa: F401  Register built-ins even outside the CLI.


def folder_path(entry: str | dict) -> str:
    return entry["path"] if isinstance(entry, dict) else entry


class ChangedOnDisk(Exception):
    """The file was updated outside the editor. Reload before saving."""


class Draft:
    """Keep all unedited policy sections and deny reasons across round trips."""

    def __init__(self, cfg: dict):
        self.original = deepcopy(cfg)
        self.data = deepcopy(cfg)

    @property
    def dirty(self) -> bool:
        return self.data != self.original

    def folders(self, key: str) -> list[str]:
        return [folder_path(entry) for entry in self.data.get(key, [])]

    def add(self, key: str, folder: str) -> bool:
        folder = os.path.normpath(folder)
        if os.path.normcase(folder) in {os.path.normcase(os.path.normpath(p)) for p in self.folders(key)}:
            return False
        self.data.setdefault(key, []).append(folder)
        return True

    def remove(self, key: str, index: int) -> None:
        del self.data[key][index]

    def enabled(self, name: str) -> bool:
        return name not in self.data.get("disabled_tools", ())

    def toggle(self, name: str) -> None:
        if name == "ult_health" or name not in registry.names():
            raise ValueError(name)
        disabled = set(self.data.get("disabled_tools", ()))
        disabled.symmetric_difference_update({name})
        if disabled == set(self.original.get("disabled_tools", ())):
            if "disabled_tools" in self.original:
                self.data["disabled_tools"] = list(self.original["disabled_tools"])
            else:
                self.data.pop("disabled_tools", None)
        else:
            self.data["disabled_tools"] = sorted(disabled)

    def save(self) -> Path:
        if runtime.read_config() != self.original:
            raise ChangedOnDisk
        saved = runtime.save_config(self.data)
        self.original = runtime.read_config()
        self.data = deepcopy(self.original)
        return saved


def snippet(params: dict[str, Any], kind: Literal["JSON", "Codex", "VS Code"]) -> str:
    """Only serialize the server command. Never write to a client's files."""
    if kind == "Codex":
        def quoted(value: Any) -> str:
            return json.dumps(value, ensure_ascii=False)

        lines = ["[mcp_servers.ultools]", f'command = {quoted(params["command"])}',
                 f'args = {quoted(params["args"])}']
        if params.get("cwd"):
            lines.append(f'cwd = {quoted(params["cwd"])}')
        if params.get("env"):
            lines.extend(["", "[mcp_servers.ultools.env]"])
            lines.extend(f"{quoted(k)} = {quoted(v)}" for k, v in params["env"].items())
        return "\n".join(lines) + "\n"
    if kind == "VS Code":
        obj = {"servers": {"ultools": {"type": "stdio", **params}}}
    elif kind == "JSON":
        obj = {"mcpServers": {"ultools": params}}
    else:
        raise ValueError(kind)
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


@dataclass(frozen=True)
class Activity:
    ts: str
    tool: str
    ok: bool
    code: str
    duration: int
    client: str


def recent_activity(directory: Path, limit: int = 100) -> list[Activity]:
    """Bound log reads; ignore diagnostics, partial writes and arbitrary metadata."""
    if limit <= 0 or not directory.is_dir():
        return []
    files: list[tuple[int, Path]] = []
    for path in directory.glob("audit-*.jsonl"):
        if not re.fullmatch(r"audit-\d{4}-\d\d-\d\d(?:-\d{6})?\.jsonl", path.name):
            continue
        try:
            if path.is_file() and not path.is_symlink():
                files.append((path.stat().st_mtime_ns, path))
        except OSError:
            continue
    rows: list[Activity] = []
    for _, path in sorted(files, reverse=True)[:4]:
        try:
            with path.open("rb") as f:
                size = f.seek(0, os.SEEK_END)
                f.seek(max(0, size - 256 * 1024))
                lines = f.read(256 * 1024).splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                obj = json.loads(line)
                if not isinstance(obj, dict) or type(obj.get("ok")) is not bool:
                    continue
                ts = datetime.fromisoformat(obj["ts"]).strftime("%m-%d  %H:%M:%S")
                tool = obj["tool"]
                if tool not in registry.names():
                    continue
                code = str(obj.get("error_code", ""))
                client = str(obj.get("client", ""))
                rows.append(Activity(
                    ts, tool, obj["ok"], code if re.fullmatch(r"E_[A-Z0-9_]{1,50}", code) else "",
                    int(obj["duration_ms"]), client if client in ("cli", "mcp-stdio") else "—",
                ))
            except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
                continue
            if len(rows) >= limit:
                return rows
    return rows


@dataclass(frozen=True)
class Probe:
    version: str
    python: str
    tools: int
    configured: bool
    workspace_ready: bool
    missing: tuple[str, ...]


async def probe_server(params: dict) -> Probe:
    """Start and close a fresh local server. No external model or business file."""
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    with anyio.fail_after(25):
        async with stdio_client(StdioServerParameters(**params)) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                listed = await session.list_tools()
                if not any(tool.name == "ult_health" for tool in listed.tools):
                    raise RuntimeError("ult_health")
                result = await session.call_tool("ult_health", {})
                env = json.loads(result.content[0].text)
                if not env.get("ok"):
                    raise RuntimeError("ult_health")
                data = env["data"]
                return Probe(data["version"], data["python"]["version"], len(listed.tools),
                             bool(data["policy"]["loaded"]), bool(data["workspace"]["exists"]),
                             tuple(data["missing"]))
