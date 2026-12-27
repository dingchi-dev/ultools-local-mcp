# CHANGELOG

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

---

## [Unreleased]

### 2.0.0 候选版

- 统一 Python 包、命令行、MCP 握手和自检版本。添加 Windows 安装器、启动器和中英桌面工作台。
- 原七项工具保留，新增文件搜索、目录树、分段续读、PDF 与 PPTX，客户端应重新发现工具。
- 策略按显式配置、本机配置、仓库模板的顺序选择。无效配置拒绝业务请求。目录、工具开关、文档限额与审计设置分别受测试约束。
- Excel 支持日期转 JSON。Word 表格共用字符预算。Office、PDF 使用已验证句柄的内存快照。
- 增加 Windows CI、真实 MCP 测试与课程样例。不再默认依赖特定 AI 客户端或某台机器的盘符。
- 迁移时请先备份个人策略。只迁移允许与拒绝目录等必要设置。自定义日志目录、关闭按日轮转和自定义日志正文字段不再支持。新配置缺省拒绝，保存后重启 MCP。

---

## [1.0.0] - 2026-11-14

首个可用版本。**可用 · 可维护 · 可回退。**

### 新增

- **7 个 MCP 工具**
  - `ult_health`（L0）环境自检
  - `ult_fs_list`（L0）列目录，敏感条目过滤且不泄露名称
  - `ult_fs_stat`（L0）元信息 + 可选 SHA256
  - `ult_fs_read_text`（L0）文本读取，自动探测 utf-8 / utf-8-sig / gbk
  - `ult_fs_write_text_new`（L1）`O_EXCL` 原子新建，**不覆盖**
  - `ult_office_excel_read`（L0）xlsx 只读
  - `ult_office_word_read`（L0）docx 只读

- **安全机制**
  - 白名单仅 `D:\workspace`
  - `D:\private` 硬编码永久禁止（`HARDCODED_DENY`）
  - 25 条敏感名规则，覆盖每一级路径
  - 句柄级权威路径校验（`GetFinalPathNameByHandleW`）
  - 重解析点 / 硬链接检测
  - JSONL 审计日志 + 脱敏

- **DSH 接入**
  - 独立 `ultools` profile（`dsh-base` + `dsh-headless` + `@local/ultools-mcp`）
  - 仅 `read-only` / `workspace-write` 两个权限预设，审批 `ask`
  - 复用 DSH 加密凭据库中的 `DEEPSEEK_API_KEY`

- **测试**：49 项（A21 / B13 / C7 / D5 / E3）

- **文档**：README / USER_GUIDE / SECURITY / TROUBLESHOOTING / CHANGELOG

### 修复

- `D:\private` 原先返回 `E_PATH_OUTSIDE_ALLOWLIST`，改为 **黑名单优先** → `E_PATH_DENIED`
- 目录枚举结果包含 `.` 和 `..` 伪条目 → 已过滤
- 不存在的路径被误映射为 `E_PATH_UNVERIFIABLE` → 区分 `E_NOT_FOUND` / `E_PATH_DENIED`
- `policy.yaml` 写了 `keep_days: 30` 但代码**从未实现** → 已实现按天清理
- `ultools-mcp.log` 用普通 `FileHandler` 无限增长 → 改用 `RotatingFileHandler`（10 MB × 5）

### 变更

- `ult_health` 描述补充「何时调用 / 不要调用」，减少无谓自检（开发期占 53% 调用量）
- MCP `instructions` 补充 5 条典型组合工作流
- `ult_fs_write_text_new` 在 `E_EXISTS` 时返回 `suggested_path`（**仅为建议**，创建时仍做独占性检查）

### 安全

- 无可绕过的删除 / 移动 / 覆盖能力
- 无任意命令执行能力
- 无 HTTP/SSE 传输（仅 stdio）

---

## 已知限制

见 [SECURITY.md](SECURITY.md) 第 8 节「遗留风险」。核心三条：

1. `write_text_new` 父目录按路径定位，存在极短竞争窗口（已缓解，未彻底消除）
2. 云端数据外传不可控
3. 敏感名规则非穷尽

---

## 不在本版本范围

HTTP/SSE/Streamable HTTP · ChatGPT/Claude/Codex 接入 · Secure MCP Tunnel ·
PDF/PPTX 读取 · 文件搜索 · 分段续读 · Office 编辑 · 删除/移动/重命名 ·
数据库/向量检索 · 图形界面
