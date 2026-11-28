# Stage 5b：官方公告索引发现

- 日期：2026-11-28
- 状态：**已实现**
- 范围：从本地索引快照或可信 HTTPS 索引页提取公告链接，支持 `{page}` 模板分页，按 6 位代码/关键词过滤，尽量从标题解析日期，跨页去重排序；可选下载原文并写入来源哈希。**不做站点专用爬虫、搜索 API、登录态或验证码绕过。**

## 1. 边界

- 输入必须是调用方给出的官方公告索引页：本地 HTML 快照，或可信 HTTPS 索引 URL；
- 相对链接按 `--base-url` 解析；索引 URL 模式默认以索引 URL 为 base；
- `--index` 可含 `{page}` 占位符，配合 `--max-pages` / `--page-start` 顺序翻页；无占位符时只取一页；
- 跨页按 `source_url` 去重；同一 URL 出现多次时优先保留带日期的标题；
- 任一页失败即停止后续页，保留已成功页结果并在 `page_errors` 记录，不重试风暴；
- 只保留主机命中可信后缀的链接；非 https、不可信主机、脚本/邮件链接会被忽略；
- 标题日期是**尽力解析**：识别 `YYYY-MM-DD`、`YYYY/MM/DD`、`YYYY年M月D日`；解析不到时留空并排在末尾，不猜测；
- `--fetch` 复用 Stage 5 的 HTTPS 抓取器，逐跳校验重定向、公网地址、内容类型与大小；
- 下载只写文件与哈希，不解析公告正文、不写 `corporate_actions.csv`、不写回测 bundle；
- 跨页合并后默认最多保留 `--max-items 50`，下载默认间隔 1 秒，避免对来源站点造成压力。

## 2. 命令

索引 URL（联网）：

```text
tradecompass discover-announcements \
  --index https://www.sse.com.cn/disclosure/index.html \
  --symbol 510300 \
  --out candidates/discovery.json
```

本地快照（离线，必须给 `--base-url`）：

```text
tradecompass discover-announcements \
  --index local-index.html \
  --base-url https://www.sse.com.cn/disclosure/index.html \
  --symbol 510300 \
  --out candidates/discovery.json
```

分页索引（`{page}` 模板）：

```text
tradecompass discover-announcements \
  --index "https://www.sse.com.cn/disclosure/index-{page}.html" \
  --symbol 510300 \
  --max-pages 3 \
  --page-start 1 \
  --out candidates/discovery.json
```

发现并下载原文：

```text
tradecompass discover-announcements \
  --index https://www.sse.com.cn/disclosure/index.html \
  --symbol 510300 \
  --trusted-host huatai-pb.com \
  --fetch \
  --source-dir candidates/sources \
  --delay 1.0 \
  --out candidates/discovery.json
```

参数：

| 参数 | 含义 |
|---|---|
| `--index` | 本地 HTML 文件或可信 HTTPS 索引 URL |
| `--base-url` | 本地索引的相对链接基准；本地文件必填 |
| `--symbol` | 6 位 ETF 代码，必填 |
| `--keyword` | 追加标题/URL 关键词，可重复 |
| `--trusted-host` | 追加可信主机后缀，可重复；内置交易所/监管后缀始终生效 |
| `--max-items` | 跨页合并后最多保留条数，默认 50 |
| `--max-pages` | 最多请求页数，默认 1；大于 1 时 `--index` 必须含 `{page}` |
| `--page-start` | 起始页号，默认 1 |
| `--fetch` | 下载发现的链接；需要 `--source-dir` |
| `--source-dir` | 下载文件目录 |
| `--delay` | 下载间隔秒数，默认 1.0 |
| `--timeout` / `--max-bytes` | 默认 20 秒 / 20 MiB |
| `--out` | 发现报告 JSON |

## 3. 发现报告

顶层字段：

| 字段 | 含义 |
|---|---|
| `schema_version` | 当前 `0.1` |
| `index_source_type` | `local` / `url` |
| `index_label` | 本地文件名或索引 URL；不含绝对路径 |
| `index_template` | 含 `{page}` 的模板；单页为空 |
| `base_url` / `base_host` | 相对链接基准与主机 |
| `symbol` / `keywords` | 本次过滤条件 |
| `discovered_count` | 截断后保留条数 |
| `total_matched` | 跨页去重后、截断前条数 |
| `truncated` | 是否因 `max_items` 截断 |
| `ignored_count` | 未命中代码/关键词或主机不可信的链接数 |
| `pages_requested` / `pages_fetched` | 请求页数 / 成功页数 |
| `page_start` | 起始页号 |
| `page_summaries` | 每页 `page` / `discovered_count` / `ignored_count` |
| `page_errors` | 失败页号与原因；有错误即停止后续页 |
| `fetch_enabled` | 是否下载 |
| `download_failures` | 下载失败条数 |
| `status` | `PASS` / `FAIL`（有页错误或下载失败即 `FAIL`） |
| `items` | 逐条发现结果 |

`items[]` 字段：

| 字段 | 含义 |
|---|---|
| `title` | 链接文本 |
| `source_url` | 解析后的绝对 HTTPS URL |
| `host` | URL 主机 |
| `announcement_date` | 从标题解析的日期，可能为空 |
| `matched_by` | `symbol` 或 `keyword:<值>` |
| `source_file` | 下载后的相对文件名；未下载为空 |
| `source_sha256` | 下载内容哈希；未下载为空 |
| `bytes` / `content_type` | 下载字节数与内容类型；未下载为空 |
| `download_status` | `not_requested` / `ok` / `failed` |
| `download_error` | 下载失败原因；成功为空 |

报告不含时间戳、绝对路径、密钥或公告正文；同一输入重复运行得到相同报告。

## 4. 与 Stage 5 / Stage 3c 的衔接

1. `discover-announcements` 只负责发现与可选下载；
2. 下载后运行 `verify-announcement-source --candidates <candidate-json> --source-dir <sources>` 复核本地/远端哈希；
3. 再对每份原文运行 `parse-announcements` 生成候选；
4. 候选仍需人工核对后，才能复制到 `corporate_actions.csv`。

发现报告的 `items[]` 已包含 `source_file` / `source_url` / `source_sha256`，可直接作为候选来源字段复用。

## 5. 安全与礼貌限制

- 索引与下载都只允许 `https`，拒绝 URL 凭据、非默认端口；
- 重定向逐跳校验可信主机与公网地址；
- 内容类型白名单与 20 MiB 上限沿用 Stage 5；
- 分页按页号顺序单线程请求；默认 1 秒下载间隔、跨页 50 条上限，不并发、不重试风暴；
- 不登录、不携带 Cookie、不绕过验证码或反爬机制。

## 6. 测试

合成测试覆盖：

- 相对链接解析、重复链接去重、脚本内容不当作链接；
- 代码/关键词过滤、不可信主机忽略、结果按标题日期倒序；
- `max_items` 截断与 `truncated` 标记；
- 本地索引与 HTTPS 索引（注入 fetcher）；
- `{page}` 模板跨页合并、跨页去重、带日期重复项优先；
- 缺页停止、页错误报告与 `FAIL` 状态、跨页 `max_items` 截断；
- 非 HTML 索引拒绝、本地索引缺少 `base_url` 拒绝、不可信 base URL 拒绝；
- 下载文件哈希、文件名、`verify-announcement-source` 复核；
- 部分下载失败的报告与 `FAIL` 状态；
- CLI 报告写入、分页参数、缺少参数时的非零退出码。

测试不访问真实网络。

## 7. 明确未做

- 站点专用适配器、跨站点分页差异处理、搜索 API 接入；
- 从表格相邻单元格提取日期、从正文提取基金名称；
- OCR、扫描件、图片型公告、验证码、加密 PDF；
- 判断公告法律效力、真实性或投资含义；
- 自动把发现结果写入 `corporate_actions.csv`、候选表或回测 bundle；
- 跨境 ETF 的外盘/汇率/净值/IOPV 对齐。
