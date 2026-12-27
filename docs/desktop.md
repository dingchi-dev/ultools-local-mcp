# ULTools 桌面工作台

在 Windows 上用这个窗口选择 AI 可访问的目录，决定哪些工具可以使用，检查 MCP 是否能正常响应，并复制客户端配置。窗口不启动 HTTP 服务，关闭窗口不会替你关闭已经连接的客户端。

![工作台示例，包含目录、工具开关、接入配置及活动记录](demo.gif)

*动画使用临时配置、虚构目录和示例活动数据，按实际 Tk 控件布局重绘。*

## 第一次打开

安装后双击项目根目录的 `start.cmd`，或在该目录运行以下 PowerShell 命令。

```powershell
.\.venv\Scripts\python.exe -m ultools desktop
```

左下角的 **English / 简体中文** 用于切换界面语言。系统的文件夹选择框和底层诊断信息可能仍使用其他语言。

### 先只开放一个练习目录

1. 用资源管理器新建一个专用文件夹，例如 `D:\Demo\Workshop`。放入一个内容简单的 `notes.txt`。盘符和名称可以自行选择。
2. 打开 **文件夹**，在 **允许访问** 一栏点 **添加**，选择刚建的目录。若其中有不希望 AI 接触的子目录，在 **拒绝访问** 一栏单独添加。拒绝规则优先。
3. 进入 **工具权限**，关闭 **新建文本**。只要这个开关保持关闭，当前工具集就只提供读取和自检能力。自检始终可用。
4. 点击右上角 **保存策略**，或按 `Ctrl+S`。返回 **工作台**，点击 **测试连接**。
5. 成功后可以看到检查时间、服务报告的 Python 版本、工具数和项目版本。默认 12 个工具，仅关闭新建文本后应为 11 个。若出现「环境待检查」，继续看下方提示。

未保存的修改只存在于当前窗口。**移出列表** 只修改访问规则，不删除磁盘上的文件。**重新载入** 或 `F5` 可以放弃未保存的改动。若另一个窗口已修改策略，保存前会要求先重新载入。保存后请重启客户端中的 MCP 服务，已启动的进程可能仍在使用旧策略。

### 把工具交给 AI 客户端

在 **接入客户端** 选取匹配的格式，再点 **复制配置**。保留已有配置，只合并 ULTools 的条目。工作台不会替你写入客户端设置，也不会上传配置。

| 格式 | 放到哪里 |
|---|---|
| JSON | 适用于使用 `mcpServers` 对象的客户端。若已有这个对象，将 `ultools` 项添加到里面。 |
| Codex · TOML | 合并到用户目录下的 `.codex/config.toml`，避免重复声明同名表。参阅 [Codex MCP 配置](https://developers.openai.com/codex/mcp)。 |
| VS Code | 按项目需要合并到 `.vscode/mcp.json` 的 `servers` 对象。参阅 [VS Code MCP 配置](https://code.visualstudio.com/docs/copilot/customization/mcp-servers)。 |

片段中的 Python 可执行文件路径属于本机。不要把含个人目录的配置提交到公开仓库。切换电脑或移动项目后，重新安装并复制新配置。

客户端重新连接后，可将以下示例中的目录改成自己的练习目录，再交给 AI。

> 调用 ult_fs_list 列出 D:\Demo\Workshop 的文件，然后只读取 notes.txt 并总结为三点。不要写入文件。

**工作台不提供聊天模型。** 本地连接自检只启动一个临时进程，依次执行初始化、列出工具和调用 `ult_health`，随后关闭连接。这能验证本机服务，不代表任何特定客户端已读取你的配置。客户端调用读取工具时，可将返回内容发送到其配置的模型，请避免开放隐私资料。

### 查看操作记录

**操作记录** 按最近时间显示最多 100 条结构化工具调用，包括工具名、结果或错误码、来源、耗时。点选一行可在底部查看完整错误码。点击 **刷新** 查看新记录。窗口只读取最近几份日志的尾部，不展示文件正文、参数或错误堆栈。

| 现象 | 处理方式 |
|---|---|
| 无法读取策略 | 检查底部路径。自定义 `ULTOOLS_CONFIG` 必须是绝对路径。请先修复无效 YAML，再点重新载入。 |
| 尚未开放文件访问 | 允许列表为空。添加专用文件夹并保存。 |
| 测试按钮不可用 | 请先保存或重新载入草稿，再发起连接测试。 |
| 测试通过但客户端仍报错 | 核实片段中的命令、策略路径及客户端是否已重启。 |
| 工具权限已关闭但客户端仍显示旧工具 | 在客户端中重启 MCP 服务并刷新工具列表。 |

## Quick start in English

1. Open `start.cmd` in the checkout and select **English** in the lower-left corner.
2. Under **Folders**, allow one dedicated practice folder. Denied paths take precedence. Under **Tools**, turn off **Create text** for read-only use.
3. Select **Save policy**, then **Overview → Test connection**. The check starts a temporary local stdio server, lists its tools, calls `ult_health` and closes the connection. It does not test a particular AI client.
4. Under **Connect**, select JSON, Codex TOML or VS Code JSON. Merge the copied ULTools entry into your existing client configuration and restart its MCP service. The app never edits client files for you.
5. Review recent calls under **Activity**. Clients may forward returned file content to their model provider. Only allow folders you intend to share.

## 验证和重新生成动画

在装有开发依赖的 Windows 环境运行以下命令。生成动画还需要 Pillow、Windows 中文字体和 PATH 中的 FFmpeg。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_desktop.py tests/test_desktop_layout.py
.\.venv\Scripts\python.exe docs/desktop_demo.py
```

测试使用隔离的临时策略和不可见窗口。演示脚本从自己创建的 Tk 控件中取出位置、文字和状态，绘制样例页面并生成 `docs/demo.gif`，不截取桌面或现有客户端。
