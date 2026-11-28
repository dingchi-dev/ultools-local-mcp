# SECURITY · 安全机制与风险

## 一、信任模型

**信任边界在工具层，不在传输层。**

```
AI 客户端 (DSH)
      ↓ MCP stdio
registry.call()  ←──────── 审计、限流、入参校验
      ↓
policy.check_access()  ←─── 白名单 / 黑名单 / 敏感名（唯一咽喉点）
      ↓
winfs.open_*_verified()  ←─ 句柄级权威路径校验（防 TOCTOU/链接绕过）
      ↓
实际文件系统
```

**换客户端不会削弱任何策略**，因为所有检查都在工具实现内部。

---

## 二、四道防线

### 防线 1：路径形态预检（`winfs.reject_illegal_path_form`）

拒绝：UNC（`\\server\`）、设备路径（`\\.\`）、扩展前缀（`\\?\`）、
驱动器相对（`C:foo`）、交替数据流（`a.txt:stream`）。

### 防线 2：实路径 + 黑白名单（`policy.check_access`）

- **黑名单优先于白名单** → 命中黑名单返回 `E_PATH_DENIED`（更具体、可审计）
- 白名单：`config/policy.yaml` 的 `allowlist`（默认空 → 拒绝一切）
- 黑名单：`denylist` + `HARDCODED_DENY`（默认空；使用者可自行加入永久禁令）

### 防线 3：敏感名（覆盖每一级路径）

对 `relative_to(allow_root).parts` 的**每一段**匹配：

```
.env  *.pem  *.key  *.pfx  *.p12  .ssh  .aws  .gnupg
id_rsa / id_dsa / id_ecdsa / id_ed25519
password / passwd / secret / credential
密码 / 口令 / 密钥 / 私钥 / 身份证 / 证件 / 银行卡 / 社保
```

- `read` / `stat` / `create` → **拒绝**（`E_SENSITIVE_DENIED`）
- `list` → **过滤**，只返回 `filtered_count`，**绝不返回名称**

### 防线 4：句柄级权威校验（`winfs.py`）

```
CreateFileW(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
   ↓
GetFinalPathNameByHandleW   → 权威路径，再跑一遍黑白名单 + 敏感名
   ↓
GetFileInformationByHandle  → 卷序列号 + 文件 ID（唯一性）
   ↓
属性位检查 → 重解析点拒绝 E_PATH_REPARSE_DETECTED
nNumberOfLinks > 1 → 硬链接拒绝 E_PATH_HARDLINK_DENIED
```

**为什么需要这一层**：路径检查与真正打开之间存在时间窗口，恶意进程可以在这期间把文件替换成指向别处的链接。用句柄拿到**已打开文件的真实路径**，才能消除这个窗口。

### 补充：创建时用 `O_CREAT | O_EXCL`

`ult_fs_write_text_new` 无法覆盖任何已有文件。最坏情况是**多出一个文件**。

---

## 三、硬编码保护

`src/ultools/policy.py`：

```python
# 默认空。使用者可把不希望被任何配置解除的路径写在这里，例如 ("D:\\private",)。
HARDCODED_DENY: tuple[str, ...] = ()
```

在 `Policy.__post_init__` 中**强制合并**进 `denylist`，因此即使 `policy.yaml` 被篡改也无法移除。

**即使 `config/policy.yaml` 被删改，即使以编程方式构造 `Policy`，也无法移除。**

---

## 四、审计日志

| 项 | 规则 |
|----|------|
| 格式 | JSONL，一天一个文件 |
| 记录字段 | `ts` / `tool` / `risk` / `ok` / `duration_ms` / `error_code` / `filtered_count` |
| **绝不记录** | 文件正文、密钥值、被过滤条目的名称 |
| 脱敏 | 正则匹配 `api_key=`、`sk-…`、`ghp_…`、`AKIA…`、私钥块；**键名命中敏感词时整个值替换** |
| 轮转 | 单文件 10 MB；超过 **30 天**自动删除 |

---

## 五、限额

| 项 | 值 |
|----|-----|
| 单次读取 | 5 MB（默认 1 MB）|
| 单次写入 | 1 MB |
| 目录列举 | 硬上限 1000，默认 200 |
| SHA256 上限 | 50 MB |
| Excel 行/列 | 5000 / 200 |
| Word 字符/表格 | 200000 / 50 |
| 调用频率 | 60 次 / 分钟 |

---

## 六、DSH profile 权限

`C:\Users\<用户名>\.dsh\profiles\ultools\cordis.patch.yml`：

| 预设 | sandbox | approval |
|------|---------|----------|
| `read-only` | read-only | ask |
| `workspace-write` | workspace-write | ask |

默认 `workspace-write`。**没有 `danger-full-access`，没有 `approval: never`。**

---

## 七、已验证的安全测试（34 项）

| 组 | 项数 | 覆盖 |
|----|------|------|
| A 路径/句柄 | 19 PASS + 2 SKIP | UNC、设备、`\\?\`、驱动器相对、ADS、`..`、多重 `..`、大小写、混合斜杠、junction、父 junction、8.3 短名、硬链接、API 失败、无文件 ID、重名、overwrite 参数、目标为目录、句柄枚举、`ERROR_MORE_DATA` |
| B 敏感/过滤 | 13 PASS | `.env`、`id_rsa`、`cert.pem`、`密码.txt`、父级「密码」、父级 `.ssh`、list 过滤（名称不泄露）、stat、create、Excel、Word、响应体、日志 |
| D 日志/异常 | 5 PASS | JSONL 合法、无正文、密钥脱敏、无过滤名、无堆栈 |
| E 限额 | 3 PASS | 读取超限、列举截断、限流 |

**真实拦截记录**：开发期 6 次越界尝试全部正确拒绝。

---

## 八、遗留风险（**未解决的，如实记录**）

| # | 风险 | 严重度 | 现状 |
|---|------|--------|------|
| 1 | `write_text_new` 父目录按路径定位 | 低 | Win32 公共 API 无法「相对句柄创建」。已用 `O_EXCL` + 创建后句柄验证 + 失败回滚缓解，**理论上仍有极短竞争窗口**。彻底消除需未文档化的 `NtCreateFile(RootDirectory=…)` |
| 2 | 回滚可能失败 | 低 | 删除失败时返回 `E_ROLLBACK_FAILED` 并保留证据，不静默成功 |
| 3 | `list` 不检测条目级硬链接 | 低 | `FILE_ID_EXTD_DIR_INFO` 不含 `nLinks`；`list` 也不返回内容 |
| 4 | 不可验证即拒绝 | — | 这是**设计选择**（fail-closed），不是缺陷 |
| 5 | 同机恶意进程 | 中 | 不防御已获得同等文件系统权限的攻击者。本工具面向**单用户本机**场景 |
| 6 | 云端数据外传 | **中** | 读取内容交给客户端后**不可控**。依赖敏感名规则拦截，但规则不可能穷尽 |
| 7 | 敏感名规则非穷尽 | 中 | 业务机密文件若名字不含敏感词，不会被拦截 |
| 8 | 2 项测试在本机跳过 | 低 | 符号链接、8.3 短名；换环境可执行 |

> **不要**把上表当成"已彻底消除"。这些是**已知且接受**的边界。

---

## 九、禁止事项（不可绕过）

| 禁止 | 机制 |
|------|------|
| 访问 `D:\private` | 硬编码 `HARDCODED_DENY` |
| 访问白名单之外 | `policy.check_access` |
| 读取密钥/证件类文件 | 敏感名规则（每一级路径）|
| 执行任意命令 | 7 个工具中不存在此能力 |
| 删除/移动/覆盖 | 工具中不存在此能力 |
| 通过链接绕过 | 句柄级 + 重解析点检测 |
| 通过 `..`/UNC/ADS 绕过 | 路径形态预检 |
