# Stage 3a：基金公告分红与份额折算核对

- 日期：2026-11-27
- 状态：**已实现**
- 范围：把官方基金公告结构化为 `corporate_actions.csv`，由工具自动核对分红除息、前复权序列、折算比例与上市前状态。Stage 3a 不自动解析 PDF/HTML；本地候选抽取见 `docs/STAGE3C-ANNOUNCEMENT-PARSER.md`，不做跨境 ETF 对齐。

## 1. 官方公告样本与口径

本阶段使用两条一手公告作为字段口径样本；工具本身不内置这些数值。

| 事件 | 一手来源与时间 | 核对字段 |
|---|---|---|
| `510300` 2026 年第一次现金分红 | 华泰柏瑞基金官网分红公告 PDF，公告送出日 2026-01-12；本地下载并提取核对时间 2026-11-27 | 分红方案 1.23 元/10 份，即 `cash_per_share = 0.123`；权益登记日 2026-01-16；除息日 2026-01-19；现金红利发放日 2026-01-27 |
| `518880` 上市前份额折算 | 华安基金官网《基金份额折算结果的公告》，发布时间 2013-07-26；网页核对时间 2026-11-27 | 折算日 2013-07-24；变更登记日 2013-07-25；折算比例 0.37761358；折算前净值 1.015；折算后净值 2.687 |
| `518880` 上市日 | 华安基金官网上市交易公告书 PDF，公告送出日 2013-07-24；公开检索时间 2026-11-27 | 上市交易日期 2013-07-29 |

官方链接：

- `https://www.huatai-pb.com/upload/pdf/1767950700103-20260109-172203-669.pdf`
- `https://huaan.com.cn/news/2013-07-25/175115_1.shtml`
- `https://www.huaan.com.cn/upload2010/2013/07/24/082522467_0_e7ff0377-1a61-39dd-96d8-30385c1af0f2.pdf`

说明：腾讯前复权序列只是**同源衍生诊断**，不是独立公告来源；官方字段来自用户提供的公告结构化表。免费公开检索与网页核对时间为 2026-11-27，非实时行情。

## 2. `corporate_actions.csv`

由上层研究流程根据官方公告填写，字段固定：

| 字段 | 适用事件 | 含义 |
|---|---|---|
| `symbol` | 全部 | 6 位 ETF 代码 |
| `event_type` | 全部 | `cash_dividend` 或 `share_conversion` |
| `announcement_date` | 全部 | 公告送出/发布日期 |
| `source_name` | 全部 | 一手公告来源名称 |
| `source_url` | 全部 | 一手公告 URL |
| `record_date` | 现金分红 | 权益登记日 |
| `ex_date` | 现金分红 | 除息日 |
| `cash_payment_date` | 现金分红 | 现金红利发放日 |
| `cash_per_share` | 现金分红 | **每份**现金分红；公告若为元/10 份必须除以 10 |
| `conversion_date` | 份额折算 | 折算日 |
| `registration_date` | 份额折算 | 变更登记日 |
| `listing_date` | 份额折算 | 上市交易日 |
| `ratio_new_per_old` | 份额折算 | 1 份旧份额折合多少新份额 |
| `nav_before` / `nav_after` | 份额折算 | 公告披露的折算前/后份额净值 |
| `notes` | 全部 | 人工备注，不参与计算 |

约束：

- `record_date ≤ ex_date ≤ cash_payment_date`；
- `conversion_date ≤ registration_date ≤ listing_date`；
- `cash_per_share > 0`，`ratio_new_per_old > 0`；
- 每个事件必须有一手来源名称和 URL；
- 事件标的必须包含在本次冻结的 `--symbols` 中。

## 3. 自动核对逻辑

### 3.1 现金分红

1. 从 `corporate_actions.csv` 生成引擎所需的 `dividends.csv`；不再手工重复填分红表。
2. 冻结不复权日线后，取除息日前一有价格交易日与除息日收盘价。
3. 计算：
   - `observed_raw_drop = prev_close - ex_close`；
   - `raw_return = ex_close / prev_close - 1`；
   - `cash_adjusted_return = (ex_close + cash_per_share) / prev_close - 1`。
4. 抓取腾讯前复权日线，计算同区间 `qfq_return`。
5. 比较 `qfq_return` 与 `cash_adjusted_return`；容差 `0.002`。  
   - 差异在容差内：`ok`；
   - 超容差：`mismatch`；
   - 缺原始或前复权价格：`price_unavailable` / `qfq_unavailable`，不伪造结果。
6. `observed_raw_drop` 只作诊断，不单独判错，因为除息日同时存在市场波动。

### 3.2 上市前份额折算

1. 用公告给出的 `ratio_new_per_old` 与 `nav_before` 验算：
   `implied_nav_after = nav_before / ratio_new_per_old`。
2. 与公告 `nav_after` 比较，容差 `0.01`。
3. 检查冻结区间内 `listing_date` 之前是否存在该标的价格行；若存在则判 `mismatch`。
4. 本阶段只支持**上市前折算**。存续期内份额折算需要调整历史持仓与整手规则，尚未实现。

## 4. CLI 与输出

```text
python -m tradecompass.cli freeze-data \
  --symbols 510300,518880 \
  --start YYYY-MM-DD --end YYYY-MM-DD \
  --corporate-actions corporate_actions.csv \
  --out bundle/
```

`--corporate-actions` 与 `--dividends` 互斥；前者优先由公告事件表生成分红表。

新增 bundle 文件：

| 文件 | 含义 |
|---|---|
| `corporate_actions.csv` | 公告事件表原样冻结 |
| `dividends.csv` | 从现金分红事件生成的引擎输入 |
| `corporate-action-checks.csv` | 每个事件的核对结果 |
| `corporate-action-checks.json` | 核对摘要、官方来源清单与逐项诊断 |
| `data-quality.json` | 新增 `corporate_actions` 与 `dividend_source` 字段 |
| `data_manifest.json` | 新增公司行动文件名、状态与来源字段 |

`freeze-data` 返回 `corporate_action_status`：`disabled` / `ok` / `partial` / `mismatch`。`partial` 表示至少一项因价格或前复权序列缺失未能核对，但其他项目完成。

## 5. 明确未做

- 不自动下载公告 PDF/HTML；本地 PDF/HTML 文本候选抽取由 Stage 3c 单独提供，完整候选仍需人工核对后写入结构化表。
- 不自动发现公告，不替代交易所或基金公司原文。
- 不把腾讯前复权序列当作独立公告证据。
- 不支持存续期内份额折算自动调整持仓。存续期折算已由 Stage 3b 单独实现，见 `docs/STAGE3B-IN-LIFE-CONVERSION.md`。
- 不做跨境 ETF 的外盘/汇率/净值/IOPV 对齐。
- 不因为核对状态为 `partial` 就补造分红、折算或价格。

## 6. 与工具边界的关系

官方公告字段属于公开事实数据，不是策略参数；但事件表如何用于生成目标权重仍由独立私有策略程序决定。公开工具只负责冻结、验算和执行，不读取私有策略源码、参数或持仓。

## 7. 真实公告冒烟记录

- 时间：2026-11-27 17:55:58 +08:00（`fetched_at`）。
- 标的：`510300`、`518880`；冻结区间 2026-01-12 → 2026-01-27。
- 一手公告样本：华泰柏瑞 2026-01-12 分红公告、华安基金 2013-07-26 折算结果公告；字段来源见第 1 节。
- 行情核对：腾讯主源 + 东财独立核对状态 `ok`，价格差异 0 行；XSHG 会话 12 个。
- 公司行动核对：2 个事件全部 `ok`；`510300` 分红通过腾讯前复权回报与现金调整回报比较，`518880` 折算通过比例/净值公式与上市前价格检查。
- `run`：PASS，全零目标份额纯执行冒烟，成交 0 笔；`verify`：PASS，校验 6 个输出文件哈希并离线重算一致。
- 该记录只验证冻结、公告核对、执行和复算链路，不验证任何策略优劣。
