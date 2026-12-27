# 从第一份文件到 AI 读写助手

读完这份指南，你可以独立完成三件事。在自己的电脑上跑一个不需要 AI 的实验，只开放一个文件夹给 AI，最后检查 AI 实际调用了哪些工具。

## 1 · 分清三个角色

| 角色 | 做什么 | 如何使用 |
|---|---|---|
| ULTools | 接受工具调用，核对权限后读取或新建文件 | 命令行直接用，或者由客户端启动 |
| 桌面工作台 | 选择目录和工具，检查服务，查看审计记录 | 双击 `start.cmd` |
| AI 客户端 | 理解你的要求，决定调用哪些工具，写出分析 | 在客户端配置 MCP stdio，重启连接 |

MCP 可以理解成 AI 客户端和外部工具约定的通信方式。这里的 stdio 表示客户端启动一个本机 Python 子进程，通过标准输入和输出传递消息，不需要在电脑上开 HTTP 端口。桌面工作台测试完成就会关闭测试进程，平时可以退出工作台。

## 2 · 第一个实验，不连接 AI

在文件资源管理器中打开项目目录，点击地址栏，键入 `powershell` 再按回车。以下命令都从该目录运行。还没有 `.venv` 时，先双击 `start.cmd`，或运行 `.\install.ps1`。

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m ultools --version
& $py -m ultools demo
& $py examples\check_classroom.py
```

- 第一行保存当前项目 Python 的位置。关掉 PowerShell 再打开时需要重新设定。
- `demo` 演示同名文件不会被覆盖。看到 `E_EXISTS` 属于这次实验的预期结果。
- `check_classroom.py` 启动真实 MCP 客户端和服务，使用临时生成的无敏感数据样例，逐个验证 12 个工具。结尾应显示 `Verified 12 tools | 平均分 90`。这两种实验都不修改你的目录权限。

## 3 · 准备一个可以反复练习的文件夹

```powershell
& $py examples\classroom.py
$dir = (Resolve-Path .\runtime\classroom).Path
$dir
```

这会生成 5 个例子。重复运行会保留已有同名文件。记住终端最后显示的绝对路径。

| 文件 | 内容 | 可以验证什么 |
|---|---|---|
| `scores.xlsx` | 小林 86，小陈 94 | 读取指定工作表、算出平均分 90 |
| `plan.docx` | 学习计划 | 找出周五的任务 |
| `lesson.pptx` | 两页幻灯片 | 逐页提取标题和要点 |
| `notes.pdf` | 英文讲义 | 提取可选中文字，查找 mean |
| `readme.txt` | 中文任务说明 | 整段读或按字节续读 |

双击 `start.cmd`。选「文件夹」，把刚生成的 `runtime\classroom` 加到允许列表。拒绝列表可保护其内部某个子目录。到「工具权限」决定是否允许新建文本。点击「保存策略」，回到「工作台」点击「测试连接」。首次连接正常的标志是显示已连接、能找到工作目录和已启用的工具。切换语言不影响权限。

如果只用命令行且还没有本机配置，也可执行 `& $py -m ultools init --workspace $dir`。此命令不会覆盖已有策略。

## 4 · 不用 AI 也能自己操作

以下操作只依赖刚才的工作目录和本机安装。需要完整状态或错误码时，在命令末尾添加 `--json`。

```powershell
& $py -m ultools health
& $py -m ultools list $dir
& $py -m ultools tree $dir --max-depth 2
& $py -m ultools search $dir --extension xlsx
& $py -m ultools stat "$dir\scores.xlsx" --hash
& $py -m ultools excel "$dir\scores.xlsx" --list-sheets
& $py -m ultools excel "$dir\scores.xlsx" --sheet 小测 --max-rows 5
& $py -m ultools word "$dir\plan.docx" --max-chars 500
& $py -m ultools pptx "$dir\lesson.pptx" --start-page 2 --max-pages 1
& $py -m ultools pdf "$dir\notes.pdf" --start-page 1
& $py -m ultools read "$dir\readme.txt"
& $py -m ultools chunk "$dir\readme.txt" --max-bytes 10
& $py -m ultools write "$dir\summary.txt" --content "小测平均分 90"
& $py -m ultools read "$dir\summary.txt"
```

最后两条需要启用新建。如果 `summary.txt` 已存在，换个新名字。文件夹必须预先存在。

### 如何判断读完了

- `chunk` 的 `offset` 是字节数。第一段从 0 开始，下一段用上一段的 `next_offset`，直到 `eof` 为真。不要直接加 10，中文可能跨字节边界。GBK 文本使用 `--encoding gbk`。
- `pdf` 和 `pptx` 的页码从 1 开始。用 `next_page` 接着读。单页本身被截断时，增大 `--max-chars` 并重读该页。扫描件没有文字层时不会自动识别图片。
- `excel` 默认读首张工作表，表头在第 1 行，最多 200 行数据和 50 列。日期按 ISO 字符串返回，公式只读上次保存的缓存值，未计算的单元格可能为空。
- `tree` 和 `search` 默认只走 3 层。`truncated` 表示输出或扫描受限，`filtered_count` 表示已过滤的条目数。搜索匹配文件名，不能全文检索。
- 用 `& $py -m ultools excel --help` 查看某个命令的全部参数。命令参数不能突破策略上限。

## 5 · 接入 AI 客户端

打开「接入客户端」，复制对应格式。也能在终端生成相同内容。

```powershell
& $py -m ultools client
& $py -m ultools client --format codex
& $py -m ultools client --format vscode
```

通用 JSON 使用 `mcpServers`，Codex 片段使用 TOML，VS Code 片段使用 `servers`。将 ULTools 条目合并进目标客户端已有配置，保留其他服务。若客户端要求逐项填写，程序使用输出中的 `command`，参数分两项填写 `-m` 以及 `ultools.mcp_server`，环境变量按 `env` 填写。DSH 用户可把相同的启动信息填进现有的 MCP 配置，仓库不附个人 profile。

重启客户端的 MCP 连接，检查工具列表里有没有 `ult_health`。配置或目录位置变化后应重新生成片段并重启。不同客户端可能使用不同的界面和审批选项，示例验证的是本地 MCP 协议。

先把下面的路径换成 `$dir` 命令实际显示的完整路径，再将这段话发给 AI。

> 只在「我的练习目录完整路径」内工作。请先列文件。读 scores.xlsx 的“小测”工作表，列出两人的分数和平均分。分别从 plan.docx、lesson.pptx 和 notes.pdf 中提取一条复习建议，并标明文件名和页码（如有）。先在对话里回答，暂时不要写文件。

核对分数和文件来源后再试第二步。

> 将刚才的结论新建为本目录下的 review.txt，若已存在请换新文件名。写完读回并告诉我保存位置。

回到工作台的「操作记录」刷新，查看工具名、时间、耗时和错误码。可以关闭新建工具后再试一次，确认客户端刷新后只剩 11 个工具。操作记录不展示正文。

## 6 · 日常管理

- **配置查找顺序**为环境变量 `ULTOOLS_CONFIG` 指向的绝对路径、仓库 `config\policy.local.yaml`、仓库模板 `config\policy.yaml`。指定了无效的显式配置时，系统拒绝业务操作，保留自检。普通安装包使用当前用户的本机应用数据目录。工作台写入本机配置，保留仓库模板。
- **换目录**时在工作台移除旧目录、添加新目录，保存并重启已连接的 MCP 服务。不要把整个磁盘或用户主目录设为练习区。
- **停止使用**时从 AI 客户端移除 ULTools 服务，关掉工作台即可。练习文件与真实业务文件相互独立，卸载时请保留需要的输出。

参阅[排错表](TROUBLESHOOTING.md)、[工作台操作](docs/desktop.md)和[数据处理说明](SECURITY.md)。
