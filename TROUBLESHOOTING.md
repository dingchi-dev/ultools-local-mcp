# Windows 排错清单

先在项目根目录打开 PowerShell，执行以下诊断。不要把包含个人路径的完整输出直接贴到公开问题中。

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m pip check
& $py -m ultools health --json
& $py examples\check_classroom.py
```

| 现象 | 处理 |
|---|---|
| 找不到 `.venv` 或 Python | 安装带 Tcl/Tk 的 Windows Python 3.12 并加入 PATH，双击 `start.cmd`。也可以执行 `.\install.ps1 -Python 'C:\Python312\python.exe'` 并换成你的实际路径 |
| PowerShell 阻止运行脚本 | 先查看脚本内容及组织策略。可以用下一节的逐条安装方式，无需更改系统策略 |
| `ready` 为 false | 看 `policy.status`、`workspace.exists` 和 `missing`。空允许列表是初次安装的默认状态 |
| `E_CONFIG` | 检查 `ULTOOLS_CONFIG`、本机 YAML 及目录格式。用绝对路径，保留模板的字段名。保存后重启 |
| `E_PATH_OUTSIDE_ALLOWLIST` | 将专门的练习文件夹加入允许列表，业务路径传绝对路径 |
| `E_PATH_DENIED` 或 `E_SENSITIVE_DENIED` | 不处理该文件。检查是否误放了私人或敏感资料 |
| `E_PATH_REPARSE_DETECTED` 或 `E_PATH_HARDLINK_DENIED` | 使用有权读取的独立普通文件 |
| `E_EXISTS` | 保留原文件，给新文件改名 |
| `E_TOO_LARGE` 或 `E_TIMEOUT` | 对文本分段，文档缩小范围，目录减少层数 |
| `E_NOT_TEXT` | 确认文件是纯文本，中文旧文件可试 `--encoding gbk` |
| `E_BAD_ARGS` | 对相应命令运行 `--help`。搜索至少指定文件名关键词或扩展名 |
| `E_TOOL_DISABLED` | 检查工具权限，重启 MCP 后重新发现工具 |
| `E_RATE_LIMIT` | 暂停调用，等待当前一分钟窗口内的请求释放 |
| 自检成功，AI 找不到工具 | 确认客户端支持 stdio，重新复制「接入客户端」中的完整路径并重启客户端。无需手工保持服务窗口 |
| PDF 文本为空或 Excel 公式为空 | 扫描件需先 OCR。工作簿需要保存计算结果。工具本身不执行宏或公式 |

## 手工安装

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c requirements.lock -e .
.\.venv\Scripts\python.exe -m ultools desktop
```

切换 Python 大版本或移动了仓库位置时，请在新目录重新安装，并更新客户端配置。保留旧目录直到新环境验收通过。
