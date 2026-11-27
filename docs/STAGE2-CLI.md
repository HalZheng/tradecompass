# Stage 2 CLI：冻结、执行、验算

- 日期：2026-11-27
- 状态：**已实现**
- 依赖：仅使用 Python 标准库网络请求与 `exchange-calendars`；不新增第三方包。

## 1. 三个命令

```text
python -m tradecompass.cli freeze-data \
  --symbols 510300,518880 \
  --start YYYY-MM-DD --end YYYY-MM-DD \
  --out bundle/ \
  --initial-cash 100000 \
  --min-commission 5

python -m tradecompass.cli run \
  --data-manifest bundle/data_manifest.json \
  --targets targets.csv \
  --out results/

python -m tradecompass.cli verify \
  --bundle bundle/ \
  --results results/
```

`freeze-data` 是唯一允许联网的步骤。`run` 与 `verify` 都只读冻结文件，不访问网络、不读取私有仓、不加载策略插件。

## 2. `freeze-data`

主要动作：

1. 从腾讯公开日线接口抓取**不复权** OHLCV，按结束日期向前翻页，过滤到指定区间。
2. 默认从东方财富公开日线接口抓取同区间**不复权**数据做独立核对；可用 `--no-verify` 关闭。
3. 用 `exchange-calendars` 的 XSHG 会话生成 `calendar.csv`；若日历不可用，退化为行情日期并写入警告，不补造价格。
4. 写出 `prices.csv`、`calendar.csv`、`dividends.csv`、`share_conversions.csv`、`data-quality.json`、`price-mismatches.csv`、`data_manifest.json`；无折算事件时 `share_conversions.csv` 保留表头。
5. `--dividends` 可把用户准备的现金分红 CSV 复制进 bundle；没有提供时写空表头，不自动猜测分红。
6. `--corporate-actions` 可把官方公告结构化事件表冻结进 bundle，自动生成 `dividends.csv`、核对分红/折算并写出检查报告；与 `--dividends` 互斥，详见 `docs/STAGE3-CORPORATE-ACTIONS.md`。
7. 成本、初始现金、整手和账户标识由命令行显式传入，并写入 `data_manifest.json`，不隐藏默认口径。

跨源核对只比较 `open/high/low/close`，容差写入 `data-quality.json`；成交量单位不作为跨源一致性依据。东财限流、代理失败或接口异常会被记录为 `unavailable`，主源数据仍可冻结，但**不会伪造核对结果，也不会短时反复重试**。

`data_manifest.json` 记录：

- 主源/核对源名称、URL 模板、抓取时间、覆盖区间、复权类型；
- 每个输出文件的路径、字节数和 SHA-256；
- 成本、初始现金、整手、账户标识；
- 数据质量与价格差异文件名。

## 3. `run`

`run` 调用 Stage 1 `PortfolioEngine`：

- 读取 `data_manifest.json`、冻结行情、日历、分红；
- 读取外部程序生成的 `targets.csv`；
- 输出 `fills.csv`、`equity.csv`、`portfolio_state.csv`、`metrics.json`；
- 把输入 `targets.csv` 原样复制进结果目录，便于离线验算；
- 写 `result_manifest.json`，记录输入哈希、输出哈希、引擎版本和指标。

`result_manifest.json` 不含时间戳、不含输入绝对路径，因而同一 bundle 与同一目标表会产生一致的输出哈希。是否公开结果目录中的 `targets.csv`，按 `docs/DECISION.md` 的“历史订单延迟公开、真样本外不实时公开”策略决定。

## 4. `verify`

`verify` 是纯离线复算器，执行两层校验：

1. 当前结果目录每个输出文件的哈希必须与 `result_manifest.json` 一致；被篡改即失败。
2. 用 `bundle/data_manifest.json` 与 `results/targets.csv` 重新运行引擎到临时目录，比较重算后的输出哈希。

它不读取原 `--targets` 路径、不访问网络、不依赖私有策略源码。成功返回 `PASS` 与被校验文件数；失败返回非零退出码并列出不一致文件。

## 5. 明确未做

- 不自动抓取基金分红公告；分红表需用户提供并核对。
- 不对跨境 ETF 自动对齐外盘、汇率、净值/IOPV 或历史折溢价。
- 不做分钟级撮合、盘口、成交量参与率、真实下单或提醒。
- 不把指数点位当 ETF 成交价。
- 不读取账户持仓或券商对账单。

## 6. 后续 Stage 3 候选

- 自动拉取并核对基金公告中的分红/折算事件；
- 513100 等跨境 ETF 的时差、汇率与净值对齐；
- 更完整的数据质量报告与多源冲突处理；
- 结果包的签名、发布策略与延迟公开工作流。

## 7. 真实数据冒烟记录

- 时间：2026-11-27 17:28:38 +08:00（`fetched_at`）。
- 标的：`510300`、`518880`；区间：2026-11-23 → 2026-11-26。
- 主源：腾讯不复权日线；独立核对源：东方财富不复权日线。
- 核对状态：`ok`，价格差异行数 0；上交所会话数 4。
- `run`：PASS，使用全零目标份额作纯执行冒烟，成交 0 笔。
- `verify`：PASS，校验 6 个输出文件哈希并重算一致。
- 该记录只验证数据冻结、执行与复算链路，不验证任何策略优劣。
