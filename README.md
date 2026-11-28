# Universal Local Tools

在 Windows 本机提供一套**通用文件工具**，通过 [MCP](https://modelcontextprotocol.io)（stdio）暴露给 AI 客户端。
当前唯一实际支持的客户端是 **DeepSeek Harness（DSH）**。

**版本**：V1.0.0　**状态**：可用 · 可维护 · 可回退

---

## 这套工具能做什么

让 AI **直接读取你本机的文件**，不必每次手动上传：

```
你说：「分析 D:\workspace\scores.xlsx，把结论存成报告」
AI 做：读 Excel → 分析 → 写新文件
```

七个工具，**只读为主 + 单一写入动作**：

| 工具 | 级别 | 用途 |
|------|------|------|
| `ult_health` | L0 | 环境自检（依赖、外部程序是否存在、策略状态）|
| `ult_fs_list` | L0 | 列目录（不递归；敏感条目被过滤且不返回名称）|
| `ult_fs_stat` | L0 | 文件元信息（大小、重解析点、硬链接数、文件 ID、可选 SHA256）|
| `ult_fs_read_text` | L0 | 读纯文本（自动探测 utf-8 / gbk / utf-8-sig）|
| `ult_fs_write_text_new` | **L1** | **新建**文本文件（`O_EXCL` 原子创建，**不覆盖**）|
| `ult_office_excel_read` | L0 | 读 `.xlsx` → 表头 + 行（只读，不执行宏）|
| `ult_office_word_read` | L0 | 读 `.docx` → 段落 + 表格（只读，不执行宏）|

---

## 明确不支持（V1 范围外）

| 操作 | 状态 |
|------|------|
| 编辑已有 Word / Excel | ❌ 只能读 |
| 编辑 / 追加已有文本 | ❌ 只能新建 |
| 删除 / 移动 / 重命名 | ❌ |
| 覆盖已有文件 | ❌ 硬性拒绝（`O_EXCL`）|
| 创建目录 | ❌ 父目录必须已存在 |
| 执行 PowerShell / CMD / 外部程序 | ❌ 工具里没有这个能力 |
| 读 PDF / PPTX | ❌ 库已装，未封装（后续版本）|
| 文件搜索、分段续读 | ❌ 后续版本 |
| HTTP / SSE 传输、ChatGPT/Claude/Codex 接入 | ❌ 暂不开发 |
| 图形界面、自启动 | ❌ |

---

## 安全边界

| 项 | 规则 |
|----|------|
| 白名单 | 在 `config/policy.yaml` 的 `allowlist` 中配置；**不配置则拒绝一切访问**（默认拒绝）|
| 黑名单 | 在 `denylist` 中配置，命中即拒绝（优先于白名单）；也可写进 `policy.py` 的 `HARDCODED_DENY` 作永久禁令 |
| 敏感名 | `.env` / `*.pem` / `*.key` / `id_rsa` / 含「密码/身份证/银行卡」等 → 拒绝或过滤（覆盖每一级路径）|
| 路径校验 | 打开句柄后用 `GetFinalPathNameByHandleW` 取权威路径再校验；`..`、UNC、设备路径、ADS、junction、符号链接、硬链接全部拦截 |
| 最坏情况 | **只会多出一个文件，不会毁掉一个文件** |
| 日志 | JSONL，不含文件正文、不含密钥、不含被过滤条目的名称 |

> ⚠️ **数据外传提示**：读取类工具返回的内容会交给 AI 客户端，**可能被发送至云端模型服务商**。
> 敏感文件请依靠上述规则拦截，或改用本地模型。

---

## 快速开始

```powershell
cd D:\workspace
dsh --profile ultools "调用 ult_health 检查环境"
```

日常使用见 [USER_GUIDE.md](USER_GUIDE.md)；出问题见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)；安全细节见 [SECURITY.md](SECURITY.md)。

---

## 目录结构

```
UniversalLocalTools/
├─ config/policy.yaml        白名单/黑名单/敏感名/限额/审计
├─ src/ultools/
│  ├─ winfs.py               Windows 句柄级路径验证（ctypes）
│  ├─ policy.py              路径与敏感名策略（唯一咽喉点）
│  ├─ audit.py               JSONL 审计 + 脱敏 + 按天清理
│  ├─ registry.py            工具注册 + 入参校验 + 限流
│  ├─ errors.py / schemas.py
│  ├─ mcp_server.py          MCP stdio 服务端
│  ├─ cli.py / __main__.py   命令行入口
│  └─ tools/{health,fs,office}.py
├─ tests/                    49 项测试（A21 B13 C7 D5 E3）
├─ logs/                     运行时生成（已 gitignore）
└─ runtime/                  运行时生成（已 gitignore）
```

配套：
- `D:\workspace\dsh-ultools-bundle\` —— DSH 用的 MCP bundle
- `D:\workspace\venv\` —— Python 3.12.10
- `C:\Users\<用户名>\.dsh\profiles\ultools\` —— DSH 独立 profile

---

## 测试

```powershell
$env:PYTHONPATH = "D:\workspace\UniversalLocalTools\src"
D:\workspace\venv\Scripts\python.exe -m pytest D:\workspace\UniversalLocalTools\tests -q
```

当前：**47 passed / 2 skipped / 0 failed**

2 项跳过是环境限制（无管理员权限创建符号链接、卷未启用 8.3 短名），**不是降级为标准**。

---

## 依赖

锁定在 `requirements.lock`。直接依赖：

```
mcp==2.3.0
PyYAML==6.0.3
pytest==9.2.0     # 仅开发
```

### 依赖升级流程

```powershell
# 1. 先 dry-run 看会改什么
D:\workspace\venv\Scripts\python.exe -m pip install --dry-run <包>==<版本>

# 2. 确认无升级/降级/替换后执行
D:\workspace\venv\Scripts\python.exe -m pip install <包>==<版本>

# 3. 跑全量测试
# 4. 更新 requirements.lock（pip freeze）
# 5. git commit
```

> ⚠️ 升级 `mcp` 前**务必确认 API 未变**（2.x 曾把 `FastMCP` 改名为 `MCPServer`）。

---

## 回滚（5 分钟内可执行）

### 回退代码到 V1.0.0

```powershell
cd D:\workspace\UniversalLocalTools
git checkout v1.0.0 -- .
git status
```

### 回退到某个提交

```powershell
git log --oneline          # 找到目标提交
git checkout <commit> -- .
```

### 卸载 DSH 接入

```powershell
# 方式1：删掉整个 profile（不影响 web profile）
Remove-Item "C:\Users\<用户名>\.dsh\profiles\ultools" -Recurse

# 方式2：只停用 MCP，保留 profile
notepad "C:\Users\<用户名>\.dsh\profiles\ultools\cordis.patch.yml"
# 追加：
#   - id: ultools-mcp
#     disabled: true
```

### 彻底移除

```powershell
Remove-Item "D:\workspace\UniversalLocalTools" -Recurse
Remove-Item "D:\workspace\dsh-ultools-bundle" -Recurse
Remove-Item "C:\Users\<用户名>\.dsh\profiles\ultools" -Recurse
```

> `D:\workspace\venv` 可保留（其他项目可能也在用）。

---

## 版本

见 [CHANGELOG.md](CHANGELOG.md)。当前基线：`v1.0.0`。
