# Universal Local AI Tools

在 Windows 本机上提供一套**通用文件工具**，通过 [MCP](https://modelcontextprotocol.io)（stdio）暴露给 AI 客户端。
不同 AI（Claude Desktop / Codex / DeepSeek Harness / 自研 Agent）调用同一套工具，无需各自开发本地文件能力。

**本版本只做 7 个工具，全部为「只读」或「仅新建」——没有删除、没有覆盖、没有移动、没有外部程序执行。**

---

## 一、7 个工具

| 工具 | 风险级 | 作用 |
|------|--------|------|
| `ult_health` | L0 | 环境自检（Python、依赖库、外部程序**是否存在**、策略、工作目录）|
| `ult_fs_list` | L0 | 列出目录（按句柄枚举，不跟随链接；敏感条目被过滤且不返回名称）|
| `ult_fs_stat` | L0 | 文件/目录元信息（大小、重解析点、硬链接数、文件 ID、可选 SHA256）|
| `ult_fs_read_text` | L0 | 读取纯文本（编码自动探测；超上限直接报错）|
| `ult_fs_write_text_new` | L1 | **新建**文本文件（`O_EXCL`，目标已存在 → `E_EXISTS`，**无覆盖能力**）|
| `ult_office_excel_read` | L0 | 读 `.xlsx`（只读模式，不执行宏）|
| `ult_office_word_read` | L0 | 读 `.docx`（段落 + 表格，有上限）|

统一返回信封：

```json
{ "ok": true,  "data": { ... }, "meta": { "tool": "...", "call_id": "...", "duration_ms": 8 } }
{ "ok": false, "error": { "code": "E_PATH_DENIED", "message": "...", "hint": "..." }, "meta": { ... } }
```

---

## 二、安全边界

| 项 | 规则 |
|----|------|
| 白名单 | **仅 `E:\AI_Workspace`** |
| 黑名单 | **`E:\文章` 永久禁止**（硬编码，无法通过配置移除）|
| 敏感名 | `.env` / `*.pem` / `*.key` / `id_rsa` / 含「密码/身份证/银行卡」等 → 拒绝或过滤 |
| 路径校验 | 打开句柄后用 `GetFinalPathNameByHandleW` 取**权威路径**再校验；`..`、UNC、设备路径、ADS、junction、符号链接、硬链接全部拦截 |
| 覆盖/删除 | **第一版不提供** |
| 外部程序 | **第一版不执行**（`ult_health` 只做存在性检查）|
| 网络 | **不提供任何 HTTP 服务**，仅 stdio |
| 自启动 | **不设置** |
| 日志 | JSONL，不含文件正文、不含密钥、不含被过滤条目的名称 |

> ⚠️ **数据隐私**：读取类工具返回的内容会交给 AI 客户端，**可能被发送至云端模型服务商**。
> 敏感文件请依靠上述黑名单/敏感名规则拦截，或改用本地模型。

---

## 三、安装

```powershell
# 1) 依赖（仅装进项目 venv）
E:\AI_Workspace\venv\Scripts\python.exe -m pip install mcp==2.3.0 PyYAML==6.0.3 pytest==9.2.0

# 2) 把 src 加入路径（或 pip install -e .）
$env:PYTHONPATH = "E:\AI_Workspace\UniversalLocalTools\src"
```

---

## 四、启动 MCP 服务（stdio）

```powershell
$env:PYTHONPATH = "E:\AI_Workspace\UniversalLocalTools\src"
E:\AI_Workspace\venv\Scripts\python.exe -m ultools.mcp_server
```

`stdout` 仅承载 JSON-RPC 协议帧；日志写入 `logs/ultools-mcp.log` 与 `stderr`。

### 客户端配置示例（Claude Desktop）

```json
{
  "mcpServers": {
    "ultools": {
      "command": "E:\\AI_Workspace\\venv\\Scripts\\python.exe",
      "args": ["-m", "ultools.mcp_server"],
      "env": { "PYTHONPATH": "E:\\AI_Workspace\\UniversalLocalTools\\src" }
    }
  }
}
```

> 网页版 ChatGPT **不会**因为本地 MCP 就获得电脑访问权限，仍需另行解决本地连接/桥接。

---

## 五、命令行用法

```powershell
python -m ultools health
python -m ultools list  "E:\AI_Workspace"
python -m ultools stat  "E:\AI_Workspace\a.txt" --hash
python -m ultools read  "E:\AI_Workspace\a.txt"
python -m ultools write "E:\AI_Workspace\new.txt" --content "hello"
python -m ultools excel "E:\AI_Workspace\t.xlsx"
python -m ultools word  "E:\AI_Workspace\t.docx"
```

加 `--json` 输出完整信封。

---

## 六、测试

```powershell
$env:PYTHONPATH = "E:\AI_Workspace\UniversalLocalTools\src"
E:\AI_Workspace\venv\Scripts\python.exe -m pytest tests -v
```

共 **49 项**：
- A 组 21 项（路径/句柄）
- B 组 13 项（敏感名/过滤）
- C 组 7 项（MCP 协议，真子进程）
- D 组 5 项（日志/脱敏/异常）
- E 组 3 项（限额）

> 其中 2 项在**无管理员权限**或**卷未启用 8.3 短名**时会被标记 `SKIP`（不是降级为标准，而是环境不具备构造条件）。

---

## 七、已知限制（如实声明）

| 限制 | 说明 |
|------|------|
| `write_text_new` 父目录按路径定位 | Win32 公共 API 无法做到"相对句柄创建"。已用 `O_EXCL` + 创建后从句柄验证 + 失败回滚缓解；**理论上仍存在极短窗口**。彻底消除需未文档化的 `NtCreateFile(RootDirectory=...)`，本版不采用 |
| 回滚可能失败 | 若删除失败，会返回 `E_ROLLBACK_FAILED` 并保留证据，不静默成功 |
| `list` 不检测条目级硬链接 | `FILE_ID_EXTD_DIR_INFO` 不含 `nNumberOfLinks`；获取需逐条打开，本版不做。`list` 不返回内容，仅名称/大小/时间 |
| 不可验证即拒绝 | 卷不提供文件 ID、路径 API 失败、`nFileIndex=0` 等情况一律拒绝（fail-closed）|
| 同机恶意进程 | 本工具面向单用户本机场景，不防御已获得同等文件系统权限的攻击者 |
| 云端外传 | 读取内容一旦交给客户端，本工具无法控制其后续去向 |

---

## 八、项目结构

```
UniversalLocalTools/
├─ config/policy.yaml        白名单/黑名单/敏感名/限额
├─ src/ultools/
│  ├─ winfs.py               Windows 句柄级路径验证（ctypes）
│  ├─ policy.py              路径与敏感名策略（唯一咽喉点）
│  ├─ audit.py               JSONL 审计 + 脱敏
│  ├─ registry.py            工具注册 + schema 校验 + 限流
│  ├─ errors.py / schemas.py
│  ├─ mcp_server.py          MCP stdio 入口
│  ├─ cli.py / __main__.py   命令行入口
│  └─ tools/{health,fs,office}.py
├─ tests/                    49 项测试
└─ logs/ runtime/            （运行时生成，已 gitignore）
```
