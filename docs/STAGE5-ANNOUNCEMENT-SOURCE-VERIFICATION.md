# Stage 5：公告候选来源核验

- 日期：2026-11-28
- 状态：**已实现**
- 范围：核验 `parse-announcements` 产出的候选是否对应可追溯的本地原文与可信 HTTPS 来源；可选下载远端原文并比对哈希。**不做公告自动发现或站点爬取**，不判断公告法律效力，不自动写入回测输入。

## 1. 边界与信任模型

- 本地核验：`source_file` 必须是相对路径且不含 `..`；文件存在，SHA-256 等于候选中的 `source_sha256`。
- 来源核验：`source_url` 必须为 `https`、不含用户名/密码、使用默认 443 端口，主机命中可信后缀（精确匹配或 `.` 子域）。
- 内置可信后缀：`sse.com.cn`、`szse.cn`、`cninfo.com.cn`、`csrc.gov.cn`；基金公司域名由调用方用 `--trusted-host` 显式追加。
- `--fetch`：在通过上述检查后下载远端文件，逐跳校验重定向目标仍在可信主机、解析到公网地址、内容类型在白名单内、大小不超过上限；比对远端 SHA-256 与候选/本地文件。
- 工具只证明“文件与声明一致、来源主机在调用方信任范围内”，**不证明公告内容真实、不替代交易所/基金公司原文、不构成法律意见**。

## 2. 命令

```text
tradecompass verify-announcement-source \
  --candidates candidates/announcement-candidates.json \
  --source-dir candidates/ \
  --trusted-host huatai-pb.com \
  --out candidates/source-verification.json
```

参数：

- `--candidates`：`parse-announcements` 产出的 `announcement-candidates.json`，也接受单个候选对象；
- `--source-dir`：本地公告原文所在目录；
- `--trusted-host`：追加可信主机后缀，可重复；内置交易所/监管后缀始终生效；
- `--fetch`：联网下载并比对远端哈希；默认完全离线；
- `--timeout` / `--max-bytes`：默认 20 秒 / 20 MiB；
- `--out`：核验报告 JSON 路径。

## 3. 核验报告

顶层字段：

| 字段 | 含义 |
|---|---|
| `schema_version` | 当前 `0.1` |
| `candidate_count` | 候选数量 |
| `fetch_enabled` | 是否请求远端抓取 |
| `trusted_hosts` | 本次生效的可信主机后缀（排序去重） |
| `summary` | `verified` / `failed` 计数 |
| `status` | `PASS` / `FAIL` |
| `results` | 逐候选核验结果 |

`results[]` 字段：

| 字段 | 含义 |
|---|---|
| `source_file` | 候选声明的本地文件名 |
| `source_url` | 候选声明的来源 URL |
| `source_sha256` | 候选声明的来源哈希 |
| `host` | URL 主机（小写） |
| `host_trusted` | 主机是否命中可信后缀 |
| `local_file_status` | `ok` / `missing` / `missing_hash` / `hash_mismatch` / `invalid` |
| `remote_status` | `not_requested` / `ok` / `hash_mismatch` / `skipped` / `local_unavailable` / `fetch_failed` |
| `remote_sha256` | 远端内容哈希（抓取时） |
| `remote_bytes` | 远端内容字节数（抓取时） |
| `remote_content_type` | 远端内容类型（抓取时） |
| `status` | `verified_offline` / `verified_remote` / `failed` |
| `reasons` | 失败原因列表 |

报告不含时间戳、绝对路径、密钥、候选正文或下载内容；同一输入重复运行得到相同报告。

## 4. 安全限制

- 仅允许 `https`，拒绝 URL 内嵌凭据与非默认端口；
- 重定向逐跳重新校验可信主机与公网地址，防止跳到非信任域或内网地址；
- 内容类型白名单：`application/pdf`、`text/html`、`text/plain`、`application/octet-stream`；
- 读取上限默认 20 MiB，超限即失败；
- 不执行、不解析下载内容中的脚本或宏，只计算哈希；
- 不发送 Cookie、不登录、不绕过验证码或反爬机制。

## 5. 测试

合成测试覆盖：

- 本地哈希一致与不一致；
- 可信主机、不可信主机、子域边界；
- 非 https、URL 凭据、非默认端口；
- `source_file` 路径穿越；
- 远端抓取匹配、哈希不一致、不可信主机不发起抓取；
- 重定向到不可信主机被拒绝；
- 回环地址被拒绝；
- CLI 报告写入与 `PASS` / `FAIL` 退出码。

测试不访问真实网络。

## 6. 明确未做

- 站点专用公告发现、分页遍历、搜索 API 接入；通用索引发现由 Stage 5b 提供，见 `docs/STAGE5B-ANNOUNCEMENT-DISCOVERY.md`；
- OCR、扫描件、图片型公告、验证码、加密 PDF；
- 判断公告法律效力、真实性或投资含义；
- 自动把候选写入 `corporate_actions.csv` 或回测 bundle；
- 站点登录、Cookie、反爬绕过；
- 跨境 ETF 的外盘/汇率/净值/IOPV 对齐。
