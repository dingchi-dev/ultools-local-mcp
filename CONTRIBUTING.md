# 贡献与验证

请从一个独立功能分支开始。Python 3.12 和 Windows 10/11 是推荐开发环境。不要提交个人配置、虚拟环境、日志、演示运行目录或任何真实业务文档。

```powershell
.\install.ps1 -Dev
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m pip check
& $py -m pytest -q --cov=ultools --cov-report=term --cov-report=xml
& $py examples\check_classroom.py
git diff --check
```

## 新工具

1. 在 `src/ultools/tools/` 定义参数、处理函数和 `ToolSpec`，在包初始化时注册。只返回 JSON 可编码类型。
2. 路径走共享策略和句柄校验，长循环增加检查点。文档使用内存快照。不要将文件正文写入日志。
3. 更新 CLI 命令表、MCP 接口、桌面名称、文档和工具数量断言。stdio 的标准输出只传协议消息。
4. 同时测试正常输入、错误参数、禁用工具、拒绝目录、非默认上限和真实客户端调用。用临时文件。只有无法构造真实 Windows 特性的测试允许按环境跳过。
5. 在 PR 中写明验证结果、跳过原因、兼容性与回滚步骤。界面改动请更新演示并只使用合成数据。

## 依赖与版本

版本以 `src/ultools/__init__.py` 为准。更新直接依赖后，在干净的开发环境中解析、安装并运行上述命令。用 `pip freeze --exclude-editable` 核对 `requirements.lock`，保留按 Python 版本区分的约束。3.11 使用支持该版本的 rpds-py。CI 在 Windows 3.11/3.12 上传 XML 覆盖报告。

在本机 Python 3.12 的一次验收中有 88 项通过，2 项由于无法创建符号链接和卷未启用 8.3 短名跳过。语句覆盖率约 85%，含真实 stdio 子进程与桌面布局。以当前 CI 结果为准。

## 发布

合并前检查两种 Python 的 CI、安装和演示。决定发布时，从已验证的主分支提交创建与包版本对应的标签和 GitHub Release，附迁移说明。不要在验证前宣称已发布。回退时可在新目录检出前一稳定提交、重新建虚拟环境并核对配置，保留原工作目录。
