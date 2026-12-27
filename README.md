# ULTools · 让 AI 只处理你选中的文件夹

[![Windows CI](https://github.com/dingchi-dev/ultools-local-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/dingchi-dev/ultools-local-mcp/actions/workflows/test.yml)
[English](README.en.md) · [中文实操](USER_GUIDE.md) · [桌面工作台](docs/desktop.md) · [安全说明](SECURITY.md) · [排错](TROUBLESHOOTING.md)

在 Windows 上给支持 MCP stdio 的 AI 客户端提供 12 个本地工具。可以查找课程资料、读取 Office 和 PDF、分段查看大文本，再把总结保存成一个新文件。新安装时允许目录为空。只想阅读时，可以关闭唯一的写入工具。

![工作台示例，展示文件夹、工具权限、活动与客户端配置](docs/demo.gif)

## 第一次用

准备 Windows 10/11 和带 Tcl/Tk 的 64 位 Python。推荐 Python 3.12，命令行也支持 3.11。首次安装需联网，桌面工作台和命令行演示不需要模型账号。

1. 将仓库解压或克隆到可写的本机目录，双击 `start.cmd`。首次启动会调用 `install.ps1` 创建项目专属的 `.venv`。
2. 在「文件夹」里只添加一个练习目录。到「工具权限」决定是否保留新建文本，再点「保存策略」。
3. 回「工作台」启动本地连接自检。它短暂地启动一个服务，检查完就会关闭。
4. 打开「接入客户端」，按目标客户端复制对应片段，合并到已有配置中并重启连接。客户端将按需启动服务。

也可以先在仓库根目录用 PowerShell 跑一次完整演示，无需开放真实文件夹。

```powershell
.\install.ps1
.\.venv\Scripts\python.exe -m ultools demo
```

示例会在临时目录搜索成绩文件，读出 86 和 94，创建写有「平均分 90」的新文件，再尝试同名写入。看到 `E_EXISTS` 后仍能读回原结果就表示成功。这个例子里的平均分由本地 Python 计算。真实场景里的分析由你接入的 AI 客户端完成。

## 工具速查

| 日常用途 | 命令行 | MCP 工具名 |
|---|---|---|
| 检查依赖、策略与工作区 | `health` | `ult_health` |
| 列出一层目录 | `list` | `ult_fs_list` |
| 按目录层级查看结构 | `tree` | `ult_fs_tree` |
| 按文件名或扩展名搜索 | `search` | `ult_fs_search` |
| 查看大小和可选校验值 | `stat` | `ult_fs_stat` |
| 完整读取文本 | `read` | `ult_fs_read_text` |
| 按字节偏移续读 UTF-8、GBK | `chunk` | `ult_fs_read_chunk` |
| 读工作簿或工作表 | `excel` | `ult_office_excel_read` |
| 读段落、表格 | `word` | `ult_office_word_read` |
| 提取 PDF 文字层 | `pdf` | `ult_pdf_read` |
| 提取幻灯片文本和表格 | `pptx` | `ult_office_pptx_read` |
| 独占新建文本，重名会拒绝 | `write` | `ult_fs_write_text_new` |

不提供覆盖、追加、删除、移动、执行命令或自动 OCR。读取的内容会传给客户端，使用云模型时可能离开本机。请用非敏感练习文件开始。详见[数据与权限边界](SECURITY.md)。

## 工作原理

```mermaid
flowchart LR
    A[AI 客户端] -->|stdio| B[MCP 服务]
    B --> R[注册表与参数检查]
    C[命令行] --> R
    D[桌面工作台] --> P[本机策略]
    P --> B
    P --> C
    R --> F[目录校验与 Windows 句柄]
    F --> T[文本及文档解析]
    R --> L[本地审计记录]
    L --> D
```

[安装与完整用例](USER_GUIDE.md) · [版本记录](CHANGELOG.md) · [贡献与测试](CONTRIBUTING.md) · [后续计划](docs/roadmap.md)
