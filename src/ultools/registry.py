"""工具注册表 + 入参校验 + 统一调度。

依赖：仅标准库（手写 JSON Schema 子集校验，不引入 jsonschema）。

校验覆盖面：type / properties / required / additionalProperties / enum /
minimum / maximum / default / maxLength / items(type)。
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import errors, schemas
from .audit import AuditLog
from .policy import Policy

Handler = Callable[[dict[str, Any], "Ctx"], dict[str, Any]]


@dataclass(slots=True)
class Ctx:
    """一次工具调用的上下文。"""

    policy: Policy
    audit: AuditLog
    call_id: str
    client: str = "unknown"
    started: float = field(default_factory=time.monotonic)

    def checkpoint(self) -> None:
        if time.monotonic() - self.started >= self.policy.limits.tool_timeout_seconds:
            raise errors.ToolError(errors.E_TIMEOUT, "超过策略处理时限，请缩小范围")


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    group: str
    risk: str  # "L0" | "L1"
    description: str
    input_schema: dict[str, Any]
    handler: Handler


_REGISTRY: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> None:
    if spec.name in _REGISTRY:
        raise RuntimeError(f"工具重复注册: {spec.name}")
    _REGISTRY[spec.name] = spec


def get(name: str) -> ToolSpec | None:
    return _REGISTRY.get(name)


def all_specs() -> tuple[ToolSpec, ...]:
    return tuple(_REGISTRY.values())


def names() -> tuple[str, ...]:
    return tuple(_REGISTRY.keys())


# ---------------------------------------------------------------------------
# 调用频率限制（滑动窗口，进程内）
# ---------------------------------------------------------------------------
_RATE_WINDOW_SECONDS = 60.0
_rate_events: list[float] = []


def reset_rate_limiter() -> None:
    """仅供测试使用。"""
    _rate_events.clear()


def _rate_limit(limit_per_minute: int) -> None:
    if limit_per_minute <= 0:
        return
    now = time.monotonic()
    while _rate_events and now - _rate_events[0] > _RATE_WINDOW_SECONDS:
        _rate_events.pop(0)
    if len(_rate_events) >= limit_per_minute:
        raise errors.ToolError(
            errors.E_RATE_LIMIT,
            f"调用频率超过 {limit_per_minute} 次/分钟",
            hint="请稍后重试",
        )
    _rate_events.append(now)


# ---------------------------------------------------------------------------
# 入参校验（JSON Schema 子集）
# ---------------------------------------------------------------------------
_TYPE_MAP: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list, tuple),
}


def _type_ok(value: Any, tname: str) -> bool:
    if tname == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if tname == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if tname == "boolean":
        return isinstance(value, bool)
    allowed = _TYPE_MAP.get(tname)
    return isinstance(value, allowed) if allowed else True


def validate_args(schema: dict[str, Any], args: Any, *, where: str = "arguments") -> dict[str, Any]:
    """校验并规范化入参（补默认值）。失败抛 ArgsError。"""
    if not isinstance(args, dict):
        raise errors.ArgsError(errors.E_BAD_ARGS, f"{where} 必须是对象")

    props: dict[str, Any] = schema.get("properties") or {}
    required: list[str] = schema.get("required") or []
    allow_extra = bool(schema.get("additionalProperties", False))

    if not allow_extra:
        extra = set(args) - set(props)
        if extra:
            raise errors.ArgsError(
                errors.E_BAD_ARGS,
                f"不允许的字段: {sorted(extra)}",
            )

    for key in required:
        if key not in args:
            raise errors.ArgsError(errors.E_BAD_ARGS, f"缺少必填字段: {key}")

    out: dict[str, Any] = {}
    for key, spec in props.items():
        if key not in args:
            if "default" in spec:
                out[key] = spec["default"]
            continue

        val = args[key]
        tname = spec.get("type")
        if tname and not _type_ok(val, tname):
            raise errors.ArgsError(
                errors.E_BAD_ARGS,
                f"字段 {key} 类型应为 {tname}，实际 {type(val).__name__}",
            )

        if "enum" in spec and val not in spec["enum"]:
            raise errors.ArgsError(
                errors.E_BAD_ARGS,
                f"字段 {key} 必须是 {spec['enum']} 之一",
            )
        if "minimum" in spec and isinstance(val, (int, float)) and val < spec["minimum"]:
            raise errors.ArgsError(errors.E_BAD_ARGS, f"字段 {key} 小于最小值 {spec['minimum']}")
        if "maximum" in spec and isinstance(val, (int, float)) and val > spec["maximum"]:
            raise errors.ArgsError(errors.E_BAD_ARGS, f"字段 {key} 超过最大值 {spec['maximum']}")
        if "maxLength" in spec and isinstance(val, str) and len(val) > spec["maxLength"]:
            raise errors.ArgsError(errors.E_BAD_ARGS, f"字段 {key} 超过最大长度 {spec['maxLength']}")

        out[key] = val

    return out


# ---------------------------------------------------------------------------
# 调度
# ---------------------------------------------------------------------------
def call(name: str, args: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    """执行一次工具调用：限流 -> 校验 -> 执行 -> 审计。异常统一转为结构化失败。"""
    t0 = time.monotonic()
    ctx.started = t0
    spec = get(name)

    # 限流（在工具查找之后，便于未知工具返回 E_NOT_FOUND 而非 E_RATE_LIMIT）
    if spec is not None:
        try:
            _rate_limit(ctx.policy.limits.calls_per_minute)
        except errors.ToolError as exc:
            dur = int((time.monotonic() - t0) * 1000)
            ctx.audit.tool_call(
                call_id=ctx.call_id, tool=spec.name, risk=spec.risk, client=ctx.client,
                ok=False, duration_ms=dur, error_code=exc.code,
            )
            return schemas.fail(exc, tool=spec.name, call_id=ctx.call_id, duration_ms=dur)

    if spec is None:
        dur = int((time.monotonic() - t0) * 1000)
        resp = schemas.fail(
            errors.ToolError(errors.E_NOT_FOUND, f"未知工具: {name}"),
            tool=name,
            call_id=ctx.call_id,
            duration_ms=dur,
        )
        ctx.audit.tool_call(
            call_id=ctx.call_id, tool=name, risk="?", client=ctx.client,
            ok=False, duration_ms=dur, error_code=errors.E_NOT_FOUND,
        )
        return resp

    try:
        if name != "ult_health":
            if ctx.policy.config_status != "loaded":
                raise errors.ToolError(errors.E_CONFIG, ctx.policy.config_error or "策略未加载")
            if name in ctx.policy.disabled_tools:
                raise errors.ToolError(errors.E_TOOL_DISABLED, "该工具已在策略中关闭")
        norm_args = validate_args(spec.input_schema, args)
        lim = ctx.policy.limits
        if name == "ult_fs_list":
            norm_args["max_entries"] = min(args.get("max_entries", lim.default_list_entries),
                                          lim.max_list_entries, 1000)
        if name == "ult_fs_read_text":
            norm_args["max_bytes"] = min(args.get("max_bytes", lim.default_read_bytes),
                                        lim.max_read_bytes, 5242880)
        data = spec.handler(norm_args, ctx)
        dur = int((time.monotonic() - t0) * 1000)
        ctx.audit.tool_call(
            call_id=ctx.call_id, tool=spec.name, risk=spec.risk, client=ctx.client,
            ok=True, duration_ms=dur,
            filtered_count=(data or {}).get("filtered_count"),
        )
        return schemas.ok(data or {}, tool=spec.name, call_id=ctx.call_id, duration_ms=dur)

    except errors.ToolError as exc:
        dur = int((time.monotonic() - t0) * 1000)
        ctx.audit.tool_call(
            call_id=ctx.call_id, tool=spec.name, risk=spec.risk, client=ctx.client,
            ok=False, duration_ms=dur, error_code=exc.code,
        )
        return schemas.fail(exc, tool=spec.name, call_id=ctx.call_id, duration_ms=dur)

    except Exception as exc:  # noqa: BLE001 - 兜底，堆栈只进日志
        dur = int((time.monotonic() - t0) * 1000)
        ctx.audit.write({
            "call_id": ctx.call_id, "tool": spec.name, "level": "error",
            "exception": type(exc).__name__,
        })
        return schemas.fail(
            errors.ToolError(errors.E_INTERNAL, "内部错误，详见日志"),
            tool=spec.name, call_id=ctx.call_id, duration_ms=dur,
        )
