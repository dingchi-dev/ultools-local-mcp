"""MCP stdio 服务端（第一版唯一传输方式）。

依据（已核对 mcp 2.3.0 实际源码与 API）：
  - `mcp.server.mcpserver.MCPServer`（2.x 中 FastMCP 的改名）
  - `server.run_stdio_async()` 内部自行接管 fd 0/1：进入时把 fd1 指向 stderr、
    fd0 指向 NUL，协议帧走私有副本；退出时还原。
    => 本模块**绝不自己 dup/dup2**，也绝不向 stdout 写任何东西。
  - Windows 下 SDK 依赖 pywin32 调用 SetStdHandle 完成 Win32 句柄槽重绑；
    缺 pywin32 会在 import 阶段失败，故它是硬依赖。

stdout 纪律：
  - 模块级无任何输出
  - 日志只走 FileHandler + StreamHandler(sys.stderr)
  - 异常只写日志与 stderr，不 print 到 stdout
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from typing import Any

from . import __version__, errors, policy, registry, runtime, schemas
import ultools.tools  # noqa: F401  触发 12 个工具注册

_LOG_DIR = runtime.log_dir()
_LOGGER = logging.getLogger("ultools.mcp")

_ERRORS_WITH_HINT = {
    errors.E_PATH_OUTSIDE_ALLOWLIST,
    errors.E_PATH_DENIED,
    errors.E_SENSITIVE_DENIED,
    errors.E_PATH_REPARSE_DETECTED,
    errors.E_PATH_HARDLINK_DENIED,
    errors.E_PATH_RACE_DETECTED,
    errors.E_PATH_UNVERIFIABLE,
}


def _configure_logging() -> None:
    """只写文件 + stderr。**不添加 stdout handler。**"""
    level_name = os.environ.get("ULTOOLS_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        # 用 RotatingFileHandler：单个日志 10 MB 封顶，保留 5 个备份，总计上限约 60 MB。
        # 普通 FileHandler 会无限增长。
        handlers.insert(
            0,
            logging.handlers.RotatingFileHandler(
                _LOG_DIR / "ultools-mcp.log",
                maxBytes=10 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            ),
        )
    except OSError:
        pass
    logging.basicConfig(
        level=level,
        handlers=handlers,
        force=True,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _make_ctx() -> registry.Ctx:
    return registry.Ctx(
        policy=_POLICY,
        audit=runtime.audit_log(_POLICY),
        call_id=schemas.new_call_id(),
        client="mcp-stdio",
    )


_POLICY: policy.Policy = policy.Policy()


def _invoke(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    """统一入口：registry 负责校验 + 策略 + 审计，并把异常转成结构化失败。"""
    global _POLICY
    if not isinstance(_POLICY, policy.Policy):
        _POLICY = policy.Policy()
    ctx = _make_ctx()
    ctx.policy = _POLICY
    result = registry.call(tool, args, ctx)
    _LOGGER.info(
        "tool=%s ok=%s code=%s",
        tool,
        result.get("ok"),
        (result.get("error") or {}).get("code", "-"),
    )
    return result


def build_server() -> Any:
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(
        name="ultools",
        title="Universal Local AI Tools",
        version=__version__,
        instructions=(
            "本机通用文件工具箱。只访问本机配置允许的目录。拒绝目录优先。"
            "所有工具返回统一信封 {ok, data|error, meta}。"
            "读取类工具的内容会返回给 AI 客户端，可能被发送至云端模型服务商。"
            "\n\n"
            "【典型组合工作流】\n"
            "1) 了解一个目录：ult_fs_list 列条目 → 对感兴趣的文件 ult_fs_stat 看大小/时间。\n"
            "2) 读一份资料：ult_fs_read_text（文本）或 ult_office_excel_read / "
            "ult_office_word_read（Office）。不需要先调 ult_health。\n"
            "3) 分析并落盘：读 → 分析 → ult_fs_write_text_new 写入新文件 → "
            "需要确认时用 ult_fs_read_text 读回校验。\n"
            "4) 保存结果时若返回 E_EXISTS，说明同名文件已存在；本工具**不会覆盖**，"
            "请改用 error.suggested_path 或换一个带日期的新文件名重新创建。\n"
            "5) 遇到 E_PATH_OUTSIDE_ALLOWLIST：说明路径不在已允许的目录内，"
            "**不要反复重试同一路径**，请告知用户把文件放到工作区内。\n"
            "\n"
            "【注意】\n"
            "- 没有删除、移动、覆盖、创建目录的能力；最坏情况只会多出一个文件。\n"
            "- ult_fs_write_text_new 的父目录必须已存在。\n"
            "- 只有怀疑环境异常时才调用 ult_health。"
        ),
        log_level="WARNING",
    )

    @server.tool(
        name="ult_health",
        description=(
            "环境健康检查：Python 版本、依赖库是否可用、外部程序是否存在（仅检测存在性，不执行）、"
            "策略是否加载、工作目录是否存在。"
        ),
    )
    def ult_health() -> dict[str, Any]:
        return _invoke("ult_health", {})

    @server.tool(
        name="ult_fs_list",
        description=(
            "列出目录内容（不递归）。按目录句柄枚举，不跟随符号链接/junction；"
            "命中敏感规则的条目会被过滤，只返回 filtered_count，不返回其名称。"
        ),
    )
    def ult_fs_list(path: str, max_entries: int | None = None) -> dict[str, Any]:
        args = {"path": path}
        if max_entries is not None:
            args["max_entries"] = max_entries
        return _invoke("ult_fs_list", args)

    @server.tool(
        name="ult_fs_stat",
        description=(
            "读取单个文件或目录的元信息（大小、类型、是否为重解析点、硬链接数、文件 ID）。"
            "可选计算 SHA256（受策略上限约束）。不返回正文。"
        ),
    )
    def ult_fs_stat(path: str, with_hash: bool = False) -> dict[str, Any]:
        return _invoke("ult_fs_stat", {"path": path, "with_hash": with_hash})

    @server.tool(
        name="ult_fs_read_text",
        description=(
            "读取纯文本文件。⚠️ 内容会返回给 AI 客户端，可能被发送至云端模型服务商；"
            "请勿用于机密文件。超上限直接报错，不静默截断。"
        ),
    )
    def ult_fs_read_text(
        path: str,
        max_bytes: int | None = None,
        encoding: str = "auto",
        with_head_tail: bool = False,
    ) -> dict[str, Any]:
        return _invoke(
            "ult_fs_read_text",
            {
                "path": path,
                **({"max_bytes": max_bytes} if max_bytes is not None else {}),
                "encoding": encoding,
                "with_head_tail": with_head_tail,
            },
        )

    @server.tool(
        name="ult_fs_write_text_new",
        description=(
            "新建文本文件。**不具备覆盖能力**：目标已存在时返回 E_EXISTS。父目录必须已存在。"
        ),
    )
    def ult_fs_write_text_new(path: str, content: str, encoding: str = "utf-8") -> dict[str, Any]:
        return _invoke(
            "ult_fs_write_text_new",
            {"path": path, "content": content, "encoding": encoding},
        )

    @server.tool(
        name="ult_office_excel_read",
        description=(
            "读取 Excel(.xlsx) 为结构化数据（表头 + 行）。只读打开，不加载样式、不执行宏。"
            "⚠️ 内容会返回给 AI 客户端，可能被发送至云端模型服务商。"
        ),
    )
    def ult_office_excel_read(
        path: str,
        sheet: str | None = None,
        header_row: int = 1,
        max_rows: int = 200,
        max_cols: int = 50,
        list_sheets: bool = False,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "path": path,
            "header_row": header_row,
            "max_rows": max_rows,
            "max_cols": max_cols,
            "list_sheets": list_sheets,
        }
        if sheet is not None:
            args["sheet"] = sheet
        return _invoke("ult_office_excel_read", args)

    @server.tool(
        name="ult_office_word_read",
        description=(
            "读取 Word(.docx) 的段落与表格（有字符/表格数量上限）。只读，不执行宏。"
            "⚠️ 内容会返回给 AI 客户端，可能被发送至云端模型服务商。"
        ),
    )
    def ult_office_word_read(
        path: str,
        include_tables: bool = True,
        max_chars: int = 50000,
        max_tables: int = 10,
    ) -> dict[str, Any]:
        return _invoke(
            "ult_office_word_read",
            {
                "path": path,
                "include_tables": include_tables,
                "max_chars": max_chars,
                "max_tables": max_tables,
            },
        )

    @server.tool(description=registry.get("ult_fs_search").description)
    def ult_fs_search(path: str, query: str = "", extension: str = "", max_depth: int = 3,
                      max_entries: int = 200) -> dict[str, Any]:
        return _invoke("ult_fs_search", locals())

    @server.tool(description=registry.get("ult_fs_tree").description)
    def ult_fs_tree(path: str, max_depth: int = 3, max_entries: int = 200) -> dict[str, Any]:
        return _invoke("ult_fs_tree", locals())

    @server.tool(description=registry.get("ult_fs_read_chunk").description)
    def ult_fs_read_chunk(path: str, offset: int = 0, max_bytes: int = 65536,
                          encoding: str = "utf-8") -> dict[str, Any]:
        return _invoke("ult_fs_read_chunk", locals())

    @server.tool(description=registry.get("ult_pdf_read").description)
    def ult_pdf_read(path: str, start_page: int = 1, max_pages: int = 10,
                     max_chars: int = 50000) -> dict[str, Any]:
        return _invoke("ult_pdf_read", locals())

    @server.tool(description=registry.get("ult_office_pptx_read").description)
    def ult_office_pptx_read(path: str, start_page: int = 1, max_pages: int = 10,
                             max_chars: int = 50000) -> dict[str, Any]:
        return _invoke("ult_office_pptx_read", locals())

    for name in _POLICY.disabled_tools:
        server.remove_tool(name)
    return server


def main() -> int:
    """stdio 入口。任何失败只写 stderr / 日志文件。"""
    _configure_logging()
    global _POLICY
    try:
        _POLICY = runtime.load_policy()
        _LOGGER.info("策略状态 %s", _POLICY.config_status)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("策略加载异常，使用默认策略")
        _POLICY = policy.Policy(config_status="invalid")

    try:
        server = build_server()
        # SDK 自管 fd 0/1 的重定向与还原，此处不介入
        import anyio

        anyio.run(server.run_stdio_async)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception:  # noqa: BLE001
        _LOGGER.exception("MCP 服务启动/运行失败")
        print("fatal: see logs/ultools-mcp.log", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
