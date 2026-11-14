# TROUBLESHOOTING · 故障排查

## 一、错误码速查

| 错误码 | 含义 | 怎么做 |
|--------|------|--------|
| `E_EXISTS` | 目标已存在 | 看 `error.suggested_path`，或换带日期的新文件名 |
| `E_NOT_FOUND` | 路径或父目录不存在 | 检查拼写；**父目录必须先存在**（无 mkdir 工具）|
| `E_PATH_OUTSIDE_ALLOWLIST` | 超出 `E:\AI_Workspace` | 把文件移进工作区 |
| `E_PATH_DENIED` | 命中黑名单（`E:\文章`）| **不允许绕过** |
| `E_SENSITIVE_DENIED` | 命中敏感名 | 改名或换文件 |
| `E_TOO_LARGE` | 超体积上限 | 读上限 5 MB，写上限 1 MB |
| `E_NOT_TEXT` | 不是文本文件 | 二进制文件无法用 `read_text` |
| `E_IS_A_DIRECTORY` | 目标是目录 | 路径要写到文件名 |
| `E_RATE_LIMIT` | 超过 60 次/分钟 | 等一分钟 |
| `E_PATH_REPARSE_DETECTED` | 遇到符号链接 / junction | 用真实路径 |
| `E_PATH_HARDLINK_DENIED` | 硬链接 | 用原始文件 |
| `E_PATH_UNVERIFIABLE` | 无法验证路径（fail-closed）| 罕见；检查卷状态 |
| `E_BAD_ARGS` | 参数不合法 | 检查字段名，工具不接受额外字段 |
| `E_INTERNAL` | 内部错误 | 看 `logs\ultools-mcp.log` |

---

## 二、常见症状

### 症状 1：DSH 完全调不到工具

```powershell
# ① 先确认 profile 存在且配置正确
dsh --profile ultools --dump-config | Select-String "ultools-mcp"

# ② 直接测服务端能不能起来
$env:PYTHONPATH = "E:\AI_Workspace\UniversalLocalTools\src"
E:\AI_Workspace\venv\Scripts\python.exe -m ultools health
```

失败时常见原因：
- `PYTHONPATH` 没设 → `ModuleNotFoundError: ultools`
- venv 路径变了
- `@local/ultools-mcp` junction 断了

### 症状 2：`dsh plugin add` 报 `ERR_PNPM_CMD_SHIM_READ_MANIFEST`

这是 web profile 的历史遗留问题（`@local/ledger`、`@local/premiere-pro-mcp` 两条坏源）。

**不影响 `ultools` profile**。若要在 web 里装插件才需要处理。

### 症状 3：`ModuleNotFoundError: ultools`

```powershell
$env:PYTHONPATH = "E:\AI_Workspace\UniversalLocalTools\src"
```

MCP 配置里也要有 `env.PYTHONPATH`。

### 症状 4：模型不调用工具，或者乱调

```powershell
# 确认工具确实暴露给了模型
dsh --profile ultools --dump-config | Select-String "serverName"
```

如果 `serverName: ultools` 在，但模型不用 —— 直接在提示词里点名：

```
调用 ult_health 工具
```

### 症状 5：写文件总是 `E_EXISTS`

- 用 `error.suggested_path` 里给的名字
- 或者用带日期/时间的新文件名

### 症状 6：`E_NOT_FOUND` 但文件明明有

多半是**父目录不存在**：

```powershell
Test-Path (Split-Path "E:\AI_Workspace\newdir\a.txt")   # 应为 True
```

V1 **没有 mkdir 工具**，请先在资源管理器里建好目录。

### 症状 7：日志文件太大

已实现轮转：
- `ultools-mcp.log`：10 MB 封顶，保留 5 个备份
- 审计日志：超过 30 天自动清理

手动清理：

```powershell
Remove-Item "E:\AI_Workspace\UniversalLocalTools\logs\*" -Force
```

### 症状 8：测试失败

```powershell
$env:PYTHONPATH = "E:\AI_Workspace\UniversalLocalTools\src"
E:\AI_Workspace\venv\Scripts\python.exe -m pytest E:\AI_Workspace\UniversalLocalTools\tests -q
```

预期：`47 passed, 2 skipped`。
2 项 skip 是环境限制（符号链接权限、8.3 短名），不是失败。

---

## 三、诊断用命令

```powershell
# 环境自检
$env:PYTHONPATH = "E:\AI_Workspace\UniversalLocalTools\src"
E:\AI_Workspace\venv\Scripts\python.exe -m ultools health

# 命令行直接调工具（绕过 AI）
E:\AI_Workspace\venv\Scripts\python.exe -m ultools list "E:\AI_Workspace"
E:\AI_Workspace\venv\Scripts\python.exe -m ultools read "E:\AI_Workspace\a.txt"
E:\AI_Workspace\venv\Scripts\python.exe -m ultools excel "E:\AI_Workspace\t.xlsx"

# 看最近的调用与错误
Get-Content "E:\AI_Workspace\UniversalLocalTools\logs\ultools-mcp.log" -Tail 30
Get-Content "E:\AI_Workspace\UniversalLocalTools\logs\audit-*.jsonl" -Tail 10

# 看配置合成结果
dsh --profile ultools --dump-config
```

---

## 四、极端情况：一切都坏了

```powershell
cd E:\AI_Workspace\UniversalLocalTools
git checkout v1.0.0 -- .        # 回退代码
```

仍然不行 → 见 README 的「回滚」章节，可完整卸载后重装。
