# TradeCompass 干净工具树交接

- 交接日期：2026-11-27（Stage 5 更新：2026-11-28）
- 仓库地址：`https://github.com/HalZheng/tradecompass`
- 干净分支：`clean-main`
- 干净 root commit：`a6029addbd320c5b3420a87a8dcace4f9d6bbf9a`
- 状态：Stage 5b，公告索引发现与候选来源核验已完成；站点专用适配器仍待做。

## 1. 重要边界

本项目复用旧的 TradeCompass 仓库地址，但**不复用旧 `main` 历史**：

- `clean-main` 是 allowlist 干净发布树的全新 root commit；
- 旧 `main` 分支仍保留在远端，历史提交可能含旧策略/研究文件；
- 若未来要把仓库整体公开，必须先处理旧分支、旧提交与默认分支；不要直接把含旧 `main` 历史的仓库设为 public；
- 本工具开源，策略闭源：公开树不得加入策略规则源码、信号实现、策略参数、阈值、私有数据、持仓、券商对账单或提醒代码；
- `clean-main` 不包含 `.workbuddy/`、旧 git 对象、临时缓存、本地密钥或真实持仓。

## 2. 换电脑后如何开始

```text
git clone --branch clean-main https://github.com/HalZheng/tradecompass tradecompass-public
cd tradecompass-public
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev,announcements]"
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check src tests
```

可选依赖说明：

- `[dev]`：pytest、ruff；
- `[announcements]`：本地 PDF 公告文本抽取；HTML/TXT 解析不需要此 extra；
- 核心 `freeze-data/run/verify/verify-announcement-source/seal-results/verify-seal/prepare-public` 不依赖 PDF 包。

Windows 使用 `.venv/Scripts/python`；macOS/Linux 使用 `.venv/bin/python`。

## 3. 已完成阶段

| 阶段 | 内容 |
|---|---|
| Stage 0/1 | allowlist 干净树、MIT/NOTICE/第三方许可、共享现金引擎、手算回归 |
| Stage 2 | `freeze-data` 腾讯主源 + 东财核对 + XSHG 日历；`run/verify` 离线复算与篡改检测 |
| Stage 3a | 官方公告事件表、分红 qfq 核对、上市前折算核对 |
| Stage 3b | 存续期折算自动调整持仓、`position-adjustments.csv` |
| Stage 3c | 本地 PDF/HTML/TXT 公告候选结构化，`parse-announcements` |
| Stage 4 | HMAC-SHA256 结果封条、`verify-seal`、延迟公开/聚合披露 |
| Stage 5 | 公告候选来源核验、可信 HTTPS 主机、可选远端哈希比对 |
| Stage 5b | 公告索引发现（含 `{page}` 分页）、代码/关键词过滤、可选下载与来源哈希 |

关键文档：

- `docs/DECISION.md`：开源工具 / 闭源策略边界
- `docs/interface.md`：CSV/JSON 数据契约
- `docs/SPEC-OPEN-ETF-ENGINE-v0.1.md`：实施规格
- `docs/STAGE1-BUNDLE-FORMAT.md`：bundle 格式
- `docs/STAGE2-CLI.md`：冻结/执行/复算
- `docs/STAGE3-CORPORATE-ACTIONS.md`：公告分红/折算核对
- `docs/STAGE3B-IN-LIFE-CONVERSION.md`：存续期折算持仓调整
- `docs/STAGE3C-ANNOUNCEMENT-PARSER.md`：本地公告解析
- `docs/STAGE4-RESULT-SEAL.md`：结果封条与延迟公开
- `docs/STAGE5-ANNOUNCEMENT-SOURCE-VERIFICATION.md`：公告候选来源核验
- `docs/STAGE5B-ANNOUNCEMENT-DISCOVERY.md`：公告索引发现
- `docs/PUBLISHING.md`：干净发布流程
- `docs/RELEASE-MANIFEST.json`：当前发布树文件哈希清单
- `docs/HANDOFF-PROMPT.md`：换机后可直接粘贴给助手的提示词

## 4. 常用命令

```text
tradecompass freeze-data --symbols 510300,518880 --start YYYY-MM-DD --end YYYY-MM-DD --out bundle/
tradecompass run --data-manifest bundle/data_manifest.json --targets targets.csv --out results/
tradecompass verify --bundle bundle/ --results results/
tradecompass parse-announcements --input local.pdf --out candidates/ --source-name "..." --source-url "..."
tradecompass verify-announcement-source --candidates candidates/announcement-candidates.json --source-dir candidates/ --trusted-host FUND_COMPANY_HOST --out candidates/source-verification.json
tradecompass discover-announcements --index "https://www.sse.com.cn/disclosure/index-{page}.html" --symbol 510300 --max-pages 3 --out candidates/discovery.json
tradecompass seal-results --results results/ --key-file local.key --key-id KEY-ID
tradecompass verify-seal --results results/ --key-file local.key
tradecompass prepare-public --results results/ --policy policy.json --as-of YYYY-MM-DD --out public/
```

`freeze-data` 允许联网；`verify-announcement-source --fetch` 与 `discover-announcements`（HTTPS 索引或 `--fetch`）也只通过可信 HTTPS 抓取器访问调用方信任的主机，并做重定向、公网地址、内容类型与大小限制；本地索引且不带 `--fetch` 时完全离线，其余命令离线。`parse-announcements` 只生成候选表，不自动写回回测输入；`discover-announcements` 只发现/下载链接，需再用 `verify-announcement-source` 核验；`verify-announcement-source` 只生成核验报告，不修改候选。`prepare-public` 只生成公开目录，不自动推送到网站或远端。

## 5. 验证基线

在干净树上应通过：

```text
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check src tests
```

`docs/RELEASE-MANIFEST.json` 应与工作树一致：无缺失文件、无额外文件、无哈希不一致。最终验收时 `pytest` 67 passed、ruff 通过、发布清单 44 文件一致。

## 6. 未完成事项

- 公告自动发现：通用索引发现与 `{page}` 分页已完成（Stage 5b），站点专用适配器、跨站点分页差异与搜索入口仍待做；
- 513100 等跨境 ETF 的时差、汇率、净值/IOPV、折溢价可靠历史对齐；
- 非对称公钥签名、密钥轮换/吊销、可信时间戳；
- 多账户、盘中撮合、真实成交量参与率；
- 将旧 `main` 历史从远端清理或切换默认分支后再整体公开。

## 7. 不要再做的事

- 不要把旧工作区整目录复制到干净树；
- 不要从旧 `main` 合并历史到 `clean-main`；
- 不要提交 `.workbuddy/`、临时输出、密钥文件、真实持仓或私有策略代码；
- 不要把 `targets.csv` 在真样本外期自动公开；
- 不要在结果不可靠时验证跨境折溢价过滤；
- 不要把 `verify-announcement-source` 的 `PASS` 当作公告真实性、法律效力或投资含义判断；它只证明文件与声明一致、来源主机在调用方信任列表内。
