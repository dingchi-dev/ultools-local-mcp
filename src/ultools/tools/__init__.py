"""工具包：导入即注册。共 12 个工具。

顺序无依赖，导入顺序即注册顺序（M1 测试会校验集合）。
"""
from __future__ import annotations

from . import browse, documents, fs, health, office  # noqa: F401  导入触发 register()

__all__ = ["browse", "documents", "fs", "health", "office"]
