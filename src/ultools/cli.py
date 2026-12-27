"""Command-line frontend to the same registry as the stdio server."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, registry, runtime, schemas, tools  # noqa: F401

COMMANDS = {
    "health": "ult_health", "list": "ult_fs_list", "tree": "ult_fs_tree",
    "search": "ult_fs_search", "stat": "ult_fs_stat", "read": "ult_fs_read_text",
    "chunk": "ult_fs_read_chunk", "write": "ult_fs_write_text_new",
    "excel": "ult_office_excel_read", "word": "ult_office_word_read",
    "pdf": "ult_pdf_read", "pptx": "ult_office_pptx_read",
}
_ALIASES = {"with_hash": "--hash", "with_head_tail": "--head-tail", "max_entries": "--max"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser("ultools", description="Windows 本地文件工具箱")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--json", action="store_true", help="输出包含状态与元数据的 JSON")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("desktop", help="启动本机管理界面")
    sub.add_parser("demo", help="在一次性目录中体验搜索、读取与新建，不改动策略")
    sub.add_parser("init", help="首次保存策略，默认不开放目录").add_argument("--workspace", type=Path)
    client = sub.add_parser("client", help="输出 MCP 客户端配置片段")
    client.add_argument("--format", choices=("json", "codex", "vscode"), default="json")
    for command, name in COMMANDS.items():
        spec = registry.get(name)
        schema = spec.input_schema
        p = sub.add_parser(command, help=spec.description.split("。")[0])
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        for key, field in schema["properties"].items():
            if key == "path":
                p.add_argument("path", help="本机绝对路径")
                continue
            flags = ["--" + key.replace("_", "-")]
            if key in _ALIASES:
                flags.append(_ALIASES[key])
            options = {"dest": key, "required": key in schema["required"], "default": argparse.SUPPRESS}
            if field["type"] == "boolean":
                options["action"] = argparse.BooleanOptionalAction
            else:
                options["type"] = int if field["type"] == "integer" else str
                options["choices"] = field.get("enum")
            p.add_argument(*flags, **options)
    return parser


def _init(workspace: Path | None) -> int:
    target = runtime.config_path()
    if target.exists():
        print("已存在策略，请在管理界面中修改。", target, file=sys.stderr)
        return 1
    if workspace is not None and not workspace.is_dir():
        print("请指定已存在的工作目录", file=sys.stderr)
        return 1
    cfg = {"version": 1, "allowlist": [str(workspace.resolve())] if workspace else [], "denylist": []}
    print(runtime.save_config(cfg))
    return 0


def _demo() -> int:
    from tempfile import TemporaryDirectory

    from .audit import AuditLog
    from .policy import Policy

    with TemporaryDirectory(prefix="ultools-demo-") as tmp:
        directory = Path(tmp) / "sample"
        directory.mkdir()
        source = directory / "scores.txt"
        source.write_text("小林 86\n小陈 94\n", encoding="utf8")
        policy = Policy(allowlist=(str(directory),))

        def run(command, path, **kwargs):
            ctx = registry.Ctx(policy, AuditLog(Path(tmp) / "logs"), schemas.new_call_id(), "demo")
            response = registry.call(COMMANDS[command], {"path": str(path), **kwargs}, ctx)
            print(command, json.dumps(response.get("data") or response.get("error"), ensure_ascii=False))
            return response

        if not run("search", directory, extension="txt")["ok"]:
            return 1
        response = run("read", source)
        if not response["ok"]:
            return 1
        scores = [int(line.split()[-1]) for line in response["data"]["content"].splitlines()]
        target = directory / "summary.txt"
        if not run("write", target, content=f"平均分 {sum(scores) / len(scores):g}")["ok"]:
            return 1
        duplicate = run("write", target, content="duplicate")
        result = run("read", target)
        return int(duplicate.get("error", {}).get("code") != "E_EXISTS"
                   or result.get("data", {}).get("content") != "平均分 90")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "desktop":
        from .desktop import main as desktop
        return desktop() or 0
    if args.cmd == "demo":
        return _demo()
    if args.cmd == "init":
        return _init(args.workspace)
    if args.cmd == "client":
        from .desktop_model import snippet
        kinds = {"json": "JSON", "vscode": "VS Code", "codex": "Codex"}
        print(snippet(runtime.client_config(), kinds[args.format]))
        return 0
    pol = runtime.load_policy()
    ctx = registry.Ctx(pol, runtime.audit_log(pol), schemas.new_call_id(), "cli")
    params = {k: v for k, v in vars(args).items() if k not in ("cmd", "json")}
    result = registry.call(COMMANDS[args.cmd], params, ctx)
    if args.json or result["ok"]:
        print(json.dumps(result if args.json else result["data"], ensure_ascii=False, indent=2))
    else:
        err = result["error"]
        print(f"[{err['code']}] {err['message']}", file=sys.stderr)
        if err.get("hint"):
            print(err["hint"], file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
