"""命令行入口：与 MCP 共用同一 registry，便于本地调试与人工操作。

用法：
    python -m ultools health
    python -m ultools list  E:\\AI_Workspace
    python -m ultools stat  E:\\AI_Workspace\\a.txt --hash
    python -m ultools read  E:\\AI_Workspace\\a.txt
    python -m ultools write E:\\AI_Workspace\\new.txt --content "hello"
    python -m ultools excel E:\\AI_Workspace\\t.xlsx
    python -m ultools word  E:\\AI_Workspace\\t.docx
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audit, errors, policy, registry, schemas
import ultools.tools  # noqa: F401  触发注册


def _load_policy() -> policy.Policy:
    cfg = Path(__file__).resolve().parents[2] / "config" / "policy.yaml"
    if cfg.exists():
        try:
            return policy.load_policy_yaml(cfg)
        except errors.ToolError:
            pass
    return policy.Policy()


def _ctx(pol: policy.Policy, client: str) -> registry.Ctx:
    audit_dir = Path(__file__).resolve().parents[2] / "logs"
    return registry.Ctx(
        policy=pol,
        audit=audit.AuditLog(audit_dir),
        call_id=schemas.new_call_id(),
        client=client,
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser("ultools", description="Universal Local AI Tools（本地工具箱）")
    p.add_argument("--json", action="store_true", help="输出完整 JSON 信封")
    sub = p.add_subparsers(dest="cmd", required=True)

    def _sub(name: str, help_text: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_text)
        # 允许 --json 也能写在子命令之后（默认 SUPPRESS 以免覆盖全局值）
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        return sp

    _sub("health", "环境健康检查")

    a = _sub("list", "列出目录")
    a.add_argument("path")
    a.add_argument("--max", type=int, default=200, dest="max_entries")

    a = _sub("stat", "文件信息")
    a.add_argument("path")
    a.add_argument("--hash", action="store_true", dest="with_hash")

    a = _sub("read", "读取文本")
    a.add_argument("path")
    a.add_argument("--max-bytes", type=int, default=1048576)
    a.add_argument("--encoding", default="auto")
    a.add_argument("--head-tail", action="store_true", dest="with_head_tail")

    a = _sub("write", "新建文本文件（不覆盖）")
    a.add_argument("path")
    a.add_argument("--content", required=True)
    a.add_argument("--encoding", default="utf-8")

    a = _sub("excel", "读取 Excel")
    a.add_argument("path")
    a.add_argument("--sheet", default=None)
    a.add_argument("--max-rows", type=int, default=200)

    a = _sub("word", "读取 Word")
    a.add_argument("path")
    a.add_argument("--max-chars", type=int, default=50000)

    return p


def _dispatch(args: argparse.Namespace) -> tuple[str, dict]:
    if args.cmd == "health":
        return "ult_health", {}
    if args.cmd == "list":
        return "ult_fs_list", {"path": args.path, "max_entries": args.max_entries}
    if args.cmd == "stat":
        return "ult_fs_stat", {"path": args.path, "with_hash": args.with_hash}
    if args.cmd == "read":
        return "ult_fs_read_text", {
            "path": args.path,
            "max_bytes": args.max_bytes,
            "encoding": args.encoding,
            "with_head_tail": args.with_head_tail,
        }
    if args.cmd == "write":
        return "ult_fs_write_text_new", {
            "path": args.path,
            "content": args.content,
            "encoding": args.encoding,
        }
    if args.cmd == "excel":
        d: dict = {"path": args.path, "max_rows": args.max_rows}
        if args.sheet:
            d["sheet"] = args.sheet
        return "ult_office_excel_read", d
    if args.cmd == "word":
        return "ult_office_word_read", {"path": args.path, "max_chars": args.max_chars}
    raise SystemExit(f"未知命令: {args.cmd}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    pol = _load_policy()
    tool, targs = _dispatch(args)
    result = registry.call(tool, targs, _ctx(pol, "cli"))

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif not result.get("ok"):
        err = result.get("error") or {}
        print(f"[{err.get('code')}] {err.get('message')}", file=sys.stderr)
        if err.get("hint"):
            print(f"提示: {err['hint']}", file=sys.stderr)
    else:
        print(json.dumps(result["data"], ensure_ascii=False, indent=2))

    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
