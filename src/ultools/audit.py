"""审计日志：JSONL、脱敏、按日轮转。

严格约束（对应设计文档 §6.2）：
  - 绝不记录文件正文（只记字节数/字符数）
  - 绝不记录密钥/口令（正则兜底脱敏）
  - 绝不记录被敏感规则过滤掉的条目名称
  - 路径只记录「相对白名单根」的形式
  - **stdout 永远不写**：本模块只写文件，不碰 sys.stdout

依赖：仅标准库。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Final

# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------
SECRET_PATTERNS: Final[tuple[re.Pattern[str], ...]] = tuple(
    re.compile(p)
    for p in (
        r"(?i)(api[_-]?key|token|secret|password|passwd|pwd|authorization)\s*[:=]\s*\S+",
        r"sk-[A-Za-z0-9_\-]{16,}",
        r"ghp_[A-Za-z0-9]{20,}",
        r"AKIA[0-9A-Z]{16}",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    )
)

REDACTED: Final = "***REDACTED***"

#: 永不写入日志的参数名（其值完全不落盘）
NEVER_RECORD_ARGS: Final[frozenset[str]] = frozenset({"content"})

#: 键名本身敏感的字段：**整个值**被替换，不做正则匹配
SENSITIVE_KEY_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?i)(api[_-]?key|access[_-]?key|secret|token|password|passwd|pwd|authorization|credential|private[_-]?key)"
)


def redact(text: str) -> str:
    out = text
    for pat in SECRET_PATTERNS:
        out = pat.sub(REDACTED, out)
    return out


def _redact_obj(obj: Any, depth: int = 0) -> Any:
    """递归脱敏。

    - 键名命中 NEVER_RECORD_ARGS -> 完全替换
    - **键名命中 SENSITIVE_KEY_PATTERN -> 整个值替换**（不依赖值的形态）
    - 字符串值 -> 正则脱敏
    """
    if depth > 6:
        return "<max-depth>"
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            sk = str(k)
            if sk in NEVER_RECORD_ARGS:
                out[sk] = f"<redacted {type(v).__name__}>"
            elif SENSITIVE_KEY_PATTERN.search(sk):
                out[sk] = REDACTED
            else:
                out[sk] = _redact_obj(v, depth + 1)
        return out
    if isinstance(obj, (list, tuple)):
        return [_redact_obj(x, depth + 1) for x in obj]
    return obj


# ---------------------------------------------------------------------------
# 日志器
# ---------------------------------------------------------------------------
class AuditLog:
    """按天分文件、可轮转的 JSONL 审计日志。线程安全。"""

    def __init__(
        self,
        log_dir: str | os.PathLike[str],
        *,
        max_file_bytes: int = 10 * 1024 * 1024,
        keep_days: int = 30,
        enabled: bool = True,
    ) -> None:
        self.dir = Path(log_dir)
        self.max_file_bytes = max_file_bytes
        #: 保留天数；<=0 表示不清理。对应 policy.yaml 的 limits/audit.keep_days。
        self.keep_days = keep_days
        self.enabled = enabled
        self._lock = threading.Lock()
        self._cleaned = False
        if enabled:
            self.dir.mkdir(parents=True, exist_ok=True)

    def _cleanup_old(self) -> None:
        """删除超过 keep_days 的审计文件。每个进程只执行一次。"""
        if self._cleaned or self.keep_days <= 0:
            return
        self._cleaned = True
        cutoff = time.time() - self.keep_days * 86400
        try:
            # 用 os.listdir 而非 Path.glob：后者内部走 os.scandir，
            # 会被测试里对 os.scandir 的 monkeypatch 干扰。
            for name in os.listdir(self.dir):
                if not re.fullmatch(r"audit-\d{4}-\d\d-\d\d(?:-\d{6})?\.jsonl", name):
                    continue
                f = self.dir / name
                try:
                    if f.is_file() and f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    continue
        except OSError:
            pass

    def _path_for(self, now: datetime) -> Path:
        return self.dir / f"audit-{now.strftime('%Y-%m-%d')}.jsonl"

    def write(self, record: dict[str, Any]) -> None:
        if not self.enabled:
            return
        now = datetime.now().astimezone()
        rec = dict(record)
        rec.setdefault("ts", now.isoformat(timespec="milliseconds"))
        safe = _redact_obj(rec)

        line = json.dumps(safe, ensure_ascii=False, separators=(",", ":")) + "\n"
        path = self._path_for(now)

        with self._lock:
            try:
                self._cleanup_old()
                self._rotate_if_needed(path)
                with open(path, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(line)
            except OSError:
                # 日志失败不能影响工具执行；静默丢弃（不写 stdout）
                pass

    def _rotate_if_needed(self, path: Path) -> None:
        try:
            if path.exists() and path.stat().st_size >= self.max_file_bytes:
                stamp = time.strftime("%H%M%S")
                path.rename(path.with_name(f"{path.stem}-{stamp}{path.suffix}"))
        except OSError:
            pass

    # ------------------------------------------------------------------ 便捷
    def tool_call(
        self,
        *,
        call_id: str,
        tool: str,
        risk: str,
        client: str,
        ok: bool,
        duration_ms: int,
        path_rel: str | None = None,
        args_meta: dict[str, Any] | None = None,
        error_code: str | None = None,
        filtered_count: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        rec: dict[str, Any] = {
            "call_id": call_id,
            "tool": tool,
            "risk": risk,
            "client": client,
            "ok": ok,
            "duration_ms": duration_ms,
        }
        if path_rel is not None:
            rec["path_rel"] = path_rel
        if args_meta:
            rec["args_meta"] = args_meta
        if error_code:
            rec["error_code"] = error_code
        # 注意：filtered_count 只记数量，绝不记被过滤的名称
        if filtered_count is not None:
            rec["filtered_count"] = filtered_count
        if extra:
            rec.update(extra)
        self.write(rec)


_NULL_LOG: Final[AuditLog] = AuditLog(".", enabled=False)


def null_log() -> AuditLog:
    """用于测试/禁用的空日志器。"""
    return _NULL_LOG
