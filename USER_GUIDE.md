# USER_GUIDE · 日常使用

## 1. 启动

```powershell
cd E:\AI_Workspace
dsh --profile ultools "你的任务"
```

**必须 `cd E:\AI_Workspace`** —— headless 的 sandbox 以启动目录作为工作区根。

| 参数 | 用途 |
|------|------|
| `--permission-mode read-only` | 只读模式（推荐用于纯分析）|
| `--permission-mode workspace-write` | 可写（默认）|
| `--json` | 输出机器可读事件流 |
| `--session-id <id>` | 继续之前的会话 |

---

## 2. 检查 MCP 是否正常

```powershell
cd E:\AI_Workspace
dsh --profile ultools "调用 ult_health，告诉我 ok 的值和 python 版本"
```

**正常**：返回 `ok: true`、`python.version: 3.12.10`。

也可以直接看日志：

```powershell
Get-Content "E:\AI_Workspace\UniversalLocalTools\logs\ultools-mcp.log" -Tail 20
```

正常时每次调用有一行：`INFO ultools.mcp tool=ult_health ok=True code=-`

---

## 3. 常用提示词

### 列目录

```
用 ult_fs_list 列出 E:\AI_Workspace\ 下有哪些文件和文件夹
```

### 读文本

```
用 ult_fs_read_text 读 E:\AI_Workspace\notes.txt，总结内容要点
```

### 读 Word

```
读 E:\AI_Workspace\report.docx，总结主要内容和段落数量
```

### 读 Excel

```
分析 E:\AI_Workspace\scores.xlsx：表头是什么、几行数据、各列最大值和平均值
```

### 分析并保存

```
读取 E:\AI_Workspace\scores.xlsx 并分析：
1. 找出每科最高分和总分排名
2. 用 ult_fs_write_text_new 把结论写到 E:\AI_Workspace\analysis_20261114.txt
3. 用 ult_fs_read_text 读回来复核
```

> **技巧**：文件名带日期，避免撞 `E_EXISTS`。

### 交叉分析（Word + Excel）

```
读 note.docx 和 sales.xlsx，交叉验证：Word 里说的目标，用 Excel 数据推算是否可达？
```

---

## 4. 确认文件创建成功

```powershell
# ① 看 AI 返回：{ "ok": true, "data": { "created": true, "bytes": 845 } }

# ② 自己看
Get-Item "E:\AI_Workspace\analysis.txt" | Select-Object Name, Length, LastWriteTime

# ③ 看内容
Get-Content "E:\AI_Workspace\analysis.txt"

# ④ 看审计
Get-Content "E:\AI_Workspace\UniversalLocalTools\logs\audit-*.jsonl" -Tail 3
```

**AI 侧确认提示词**：

```
创建后用 ult_fs_stat 检查文件大小，再用 ult_fs_read_text 读回来给我看
```

---

## 5. 工作流示例（已验证）

```
cd E:\AI_Workspace
dsh --profile ultools --permission-mode workspace-write "请依次完成：
1. 用 ult_fs_list 列出 E:\AI_Workspace\ultools_acceptance 的内容
2. 用 ult_office_excel_read 读 sales.xlsx 并分析
3. 用 ult_office_word_read 读 note.docx
4. 把分析结论用 ult_fs_write_text_new 写到 E:\AI_Workspace\ultools_acceptance\result.txt
5. 对同一路径再创建一次，确认被拒绝并报告错误码"
```

---

## 6. 遇到失败时先看什么

按顺序：

1. **看 `error.code`** —— 见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
2. **路径是否在 `E:\AI_Workspace` 内**
3. **父目录是否存在**（没有 mkdir 工具，不会自动建目录）
4. **是否重名**（`E_EXISTS`）
5. **是否敏感名**（`.env`、含「密码」等）
6. **是否超体积**（读 5 MB / 写 1 MB）
7. **服务是否活着**（跑一次 `ult_health`）

---

## 7. 明确的禁止事项

| 禁止 | 说明 |
|------|------|
| 访问 `E:\文章` | 硬编码禁止，任何参数都绕不过 |
| 访问 `E:\AI_Workspace` 之外 | 白名单 |
| 让 AI 执行 PowerShell / CMD | 工具没有这个能力 |
| 删除 / 移动 / 覆盖文件 | 工具没有这个能力 |
| 试图绕过安全边界 | 工具会拒绝，不要反复重试同一路径 |

---

## 8. 常见误区

| 误区 | 实际 |
|------|------|
| “先跑 ult_health 再干活” | **不需要**。直接读写即可，工具自己会报准确的错误 |
| “写失败就换个名字乱试” | 看 `error.suggested_path`，工具已给出可用名 |
| “读不了 PDF 是坏了” | V1 不支持 PDF，属设计范围 |
| “能不能直接改这个 Excel” | 不能，V1 只读 Office |
