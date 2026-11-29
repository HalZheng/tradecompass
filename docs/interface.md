# 数据接口 v0.1：公开工具 ↔ 闭源策略

- 日期：2026-11-27
- 状态：**v0.1 已拍板并冻结**；本文件定义数据契约，不是项目 SPEC，不含实现代码。字段不兼容变化必须升为 `0.2`，历史结果不得静默重算为新口径。
- 关联：`docs/DECISION.md`
- 目标：公开仓 `tradecompass` 与独立私有仓只通过普通文件通信。公开仓不 import 私有模块，不加载策略插件，不知道策略源码或参数。

## 0. 通用约定

- 编码 UTF-8，换行 LF；CSV 第一行为表头，字段名区分大小写。
- 日期均为 `YYYY-MM-DD`，按北京时间/上交所交易日解释；时间不进入本版接口。
- `symbol` 为 6 位场内代码，如 `510300`、`518880`；不带交易所后缀。
- 价格一律为**不复权成交价**，单位元；`target_weight` 为小数，`0.5` 表示 50%。
- 金额、份额用普通十进制字符串/数字；禁止 Excel 公式、科学计数法或本地化千分位。
- 所有文件必须可离线校验；接口不要求网络、不传密钥、不传持仓账户标识之外的个人信息。
- `account_id` 为不透明字符串，只用于区分同一批回测中的账户，不能包含姓名、券商账号或金额。
- 策略规则源码、参数、阈值、信号实现、规则语义名称均不进入公开接口；`strategy_version` 只能是无语义的不透明标识，`strategy_fingerprint` 是私有源码+参数+输入快照的 SHA-256。
- `schema_version` 当前固定为 `0.1`；字段不兼容变化必须升版本，不能静默改语义。
- 缺数据、停牌、无成交必须分别标记；不得补造可成交价格，不得把指数点位当 ETF 成交价。
- 本接口不包含提醒、自动下单、AI 决策、分钟级撮合、真实持仓读取。

## 1. 三个 CSV 的职责

| 文件 | 生成方 | 读取方 | 作用 |
|---|---|---|---|
| `portfolio_state.csv` | 公开工具 | 私有策略 | 告诉策略“截至信号日收盘，账户里有什么、可用现金多少” |
| `targets.csv` | 私有策略 | 公开工具 | 只告诉工具“下一可交易日想持有多少”，不解释为什么 |
| `fills.csv` | 公开工具 | 结果复算器 / 私有仓 | 记录实际成交、拒单、逐笔现金与校验值 |

数据 manifest、交易日历、分红事件、结果校验清单使用 JSON，不属于这三个 CSV。

## 2. `portfolio_state.csv`

一行 = 一个账户、一个信号日、一个标的。账户级现金字段在每行重复，便于纯 CSV 处理。

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `schema_version` | string | 是 | `0.1` |
| `as_of_date` | date | 是 | 信号日收盘；不得包含该日之后信息 |
| `account_id` | string | 是 | 不透明账户标识 |
| `symbol` | string | 是 | 6 位 ETF 代码 |
| `shares` | int | 是 | 当前实际持有份额；未持有为 `0` |
| `close_raw` | decimal | 是 | 信号日不复权收盘价；无有效行情则空 |
| `position_value` | decimal | 是 | `shares × close_raw`；无行情时按冻结估值规则另标，不填造价格 |
| `cash_available` | decimal | 是 | 下一开盘可用于下单的现金，不含未发放分红 |
| `cash_pending_settlement` | decimal | 是 | 已宣告但未到现金发放日的分红；在除息日收盘确认，避免与含息收盘价重复计入；不得用于成交 |
| `equity_total` | decimal | 是 | `cash_available + cash_pending_settlement + 所有持仓市值` |
| `current_weight` | decimal | 是 | 该标的持仓市值 / `equity_total` |
| `listed` | bool | 是 | 该日是否已完成上市；上市前不得有可交易业绩 |
| `tradable_next_session` | bool | 是 | 根据日历与公告，下一交易日是否可交易 |
| `data_quality_flag` | enum | 是 | `ok` / `missing_bar` / `zero_volume` / `suspended` / `source_mismatch` |
| `data_manifest_sha256` | string | 是 | 本状态使用的冻结数据清单哈希 |

约束：

- `cash_available ≥ 0`；`cash_pending_settlement ≥ 0`；`equity_total > 0`。
- 现金分红的份额资格在**权益登记日收盘**确定；应收现金在**除息日收盘**进入 `cash_pending_settlement`，发放日转入 `cash_available`。登记日不得同时按含息收盘价持仓和计入 pending，否则权益会重复计算。
- `data_quality_flag != ok` 时，公开工具不得在对应缺失/停牌日生成可成交价格。
- 该快照只能使用 `as_of_date` 当日及之前已发布/已可用的数据。

## 3. `targets.csv`

一行 = 一个账户、一个信号日、一个标的的目标。策略不输出价格预测、评分、理由文本或私有参数。

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `schema_version` | string | 是 | `0.1` |
| `signal_date` | date | 是 | 生成目标的信号日收盘 |
| `effective_date` | date | 是 | 期望成交日；默认必须是 `signal_date` 后第一个可交易日 |
| `account_id` | string | 是 | 与 `portfolio_state.csv` 一致 |
| `symbol` | string | 是 | 6 位 ETF 代码 |
| `target_kind` | enum | 是 | `weight` 或 `shares` |
| `target_weight` | decimal | 条件 | `target_kind=weight` 时必填，绝对权重，允许小于 1 留现金 |
| `target_shares` | int | 条件 | `target_kind=shares` 时必填，必须为 100 的整数倍 |
| `lot_size` | int | 是 | 场内 ETF 固定 `100` |
| `price_policy` | enum | 是 | 当前仅 `next_open` |
| `cash_policy` | enum | 是 | 当前仅 `available_only` |
| `allow_partial_fill` | bool | 是 | 是否允许因资金/涨跌停未足额成交；当前默认 `true`，但不假定全额成交 |
| `strategy_version` | string | 是 | 无语义的不透明版本标识，不得含规则名、参数或阈值 |
| `strategy_fingerprint` | string | 是 | 私有策略源码 + 参数 + 输入快照的 SHA-256；只用于验版本，不反推规则 |

约束：

- 同一 `signal_date + account_id` 下，所有 `target_weight` 之和必须 `≤ 1`；剩余部分为现金，不允许杠杆。
- `target_weight` 与 `target_shares` 不得同时有值；未使用字段留空。
- `effective_date` 必须晚于 `signal_date`，且由公开交易日历判定为可交易日。
- 工具不读取、不要求 `reason`、评分、信号说明或任何自由文本。
- 工具不得根据 `targets.csv` 反推策略规则；指纹只做一致性校验。

## 4. `fills.csv`

一行 = 一个订单终态，包含成交和拒单。`cash_after` 必须按同日订单提交顺序逐笔更新，不能只记录日终现金。

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `schema_version` | string | 是 | `0.1` |
| `order_ref` | string | 是 | 由 `targets.csv` 行内容生成的不透明哈希 |
| `signal_date` | date | 是 | 信号日 |
| `submission_date` | date | 是 | 订单提交日；无延迟时等于信号日 |
| `effective_date` | date | 是 | 期望成交日 |
| `fill_date` | date | 条件 | 实际成交日；拒单/顺延为空 |
| `account_id` | string | 是 | 不透明账户标识 |
| `symbol` | string | 是 | 6 位 ETF 代码 |
| `side` | enum | 是 | `buy` / `sell` |
| `requested_quantity` | int | 是 | 计划份额 |
| `filled_quantity` | int | 是 | 实际成交份额；拒单为 `0` |
| `price_raw` | decimal | 条件 | 不复权成交价，含滑点；拒单/顺延为空 |
| `fee` | decimal | 是 | 该笔佣金、印花税、过户费合计；拒单为 `0` |
| `cash_after` | decimal | 是 | 该笔订单处理后的可用现金，必须 `≥ 0` |
| `position_after` | int | 是 | 该标的在该笔处理后的份额 |
| `status` | enum | 是 | `filled` / `rejected` / `deferred` |
| `reject_reason` | enum | 条件 | `margin` / `limit_up` / `limit_down` / `halted` / `missing_bar` / `prelisting` / `t_plus_1` / `invalid_target` / `unknown`；成交为空 |
| `strategy_fingerprint` | string | 是 | 对应 `targets.csv` 的指纹 |
| `data_manifest_sha256` | string | 是 | 对应冻结数据清单哈希 |

约束：

- 卖单先于买单处理时，买单可以使用已成交卖单释放的现金；若卖单被拒/顺延，不得假定这部分现金可用。
- `status=deferred` 的订单保留同一 `order_ref`，后续可继续出现终态行，不能重复计数收益。
- 分红现金只在公告发放日进入 `cash_available`；不得同时用复权/总收益序列再计一次。
- `price_raw` 必须是实际可成交的不复权价，不得使用指数点位或补造价格。
- 每笔记录都要能追溯到 `signal_date → effective_date/fill_date → price_raw → quantity → fee → cash_after`。

## 5. 配套 JSON（不是 CSV）

### `data_manifest.json`

至少包含：`schema_version`、`source_name`、`source_url`、`fetched_at`、`coverage_start`、`coverage_end`、`adjustment_type`、`calendar_sha256`、`dividend_events_sha256`、每个原始文件的路径/字节数/SHA-256、缺失日期与复权类型说明。

### `result_manifest.json`

至少包含：输入三张 CSV 的 SHA-256、`data_manifest.json` 的 SHA-256、输出净值/指标/逐笔账本的 SHA-256、引擎版本、命令、随机种子（如适用）、运行时间。公开复算包按“历史订单延迟公开、未来订单不实时公开”策略发布：已完成历史区间可包含冻结 `targets.csv` / `orders.csv`；真样本外观察期内只公开聚合指标、指纹和哈希，至少 6 个月后按批次决定是否公开对应订单表。不包含目标表/订单表时不能声称复现具体策略。

## 6. 执行流程

1. 公开工具读取冻结行情、日历、分红事件，生成 `portfolio_state.csv`。
2. 私有策略独立进程读取 `portfolio_state.csv` 与公开数据，生成 `targets.csv`；不继承公开工具类，不公开源码。
3. 公开工具读取 `targets.csv`，按 `next_open`、`available_only`、整手、费用、T+1、涨跌停/停牌规则撮合。
4. 公开工具输出 `fills.csv`、净值曲线、指标与 `result_manifest.json`。
5. 结果复算器用公开仓代码 + 冻结数据 + `targets.csv` + manifest 重算并验证输出哈希；公开复算包只包含已完成历史区间的目标表，真样本外观察期内的目标表留在私有仓。
6. 真样本外期间只追加记录，不改规则；改动参数即重置样本外起点。

## 7. 校验规则

- 时间：不得出现 `effective_date < signal_date` 或信号日之后的信息回灌。
- 上市：标的上市前不得产生成交、收益或持仓。
- 现金：`cash_available` 与 `cash_after` 不得为负；未发放分红不得用于成交。
- 权重：目标绝对权重和 `≤ 1`；不归一化后偷偷满仓。
- 整手：买卖份额为 100 的整数倍；不足一手不成交。
- 成交：收盘信号默认下一可交易日开盘执行；缺行情、停牌、无成交分别标记。
- 费用：每笔费用与 `result_manifest.json` 中的成本配置一致；滑点进入成交价，费用单列。
- 对账：期末权益 = 可用现金 + 未结算现金 + 按不复权收盘价计量的持仓市值；分红不重复计入。
- 确定性：同一输入、同一引擎版本、同一命令必须得到同一输出哈希。

## 8. 最小示例（构造数据，非真实策略）

`portfolio_state.csv`：

```csv
schema_version,as_of_date,account_id,symbol,shares,close_raw,position_value,cash_available,cash_pending_settlement,equity_total,current_weight,listed,tradable_next_session,data_quality_flag,data_manifest_sha256
0.1,2026-01-06,DEMO,510300,600,10,6000,20,0,8020,0.748129,true,true,ok,abc123
0.1,2026-01-06,DEMO,518880,100,20,2000,20,0,8020,0.249377,true,true,ok,abc123
```

`targets.csv`：

```csv
schema_version,signal_date,effective_date,account_id,symbol,target_kind,target_weight,target_shares,lot_size,price_policy,cash_policy,allow_partial_fill,strategy_version,strategy_fingerprint
0.1,2026-01-06,2026-01-07,DEMO,510300,weight,0.5,,100,next_open,available_only,true,v1,def456
0.1,2026-01-06,2026-01-07,DEMO,518880,weight,0.5,,100,next_open,available_only,true,v1,def456
```

`fills.csv`：

```csv
schema_version,order_ref,signal_date,submission_date,effective_date,fill_date,account_id,symbol,side,requested_quantity,filled_quantity,price_raw,fee,cash_after,position_after,status,reject_reason,strategy_fingerprint,data_manifest_sha256
0.1,ordA,2026-01-06,2026-01-06,2026-01-07,2026-01-07,DEMO,510300,sell,200,200,10,5,2015,400,filled,,def456,abc123
0.1,ordB,2026-01-06,2026-01-06,2026-01-07,2026-01-07,DEMO,518880,buy,100,100,20,5,10,200,filled,,def456,abc123
```

示例中的价格与哈希均为构造占位值，不是 2026-01-06 的真实行情；代码沿用两只目标 ETF 的 6 位代码以便直接作为格式样例。该例对应期末现金 10 元、总权益 8,010 元，可用于回归测试。

## 9. 已拍板事项

- 公开仓许可证：**MIT**；不做双许可，后续若需专利/贡献者治理另开决策记录。
- 策略闭源范围：规则源码、参数、阈值、信号实现、规则语义名称均不公开；只公开不透明版本标识与 SHA-256 指纹。
- 复算包发布：历史已完成区间可公开冻结目标表/订单表；真样本外期间只公开聚合指标、指纹和输出哈希，至少 6 个月后再按批次决定订单表是否公开。
- 私有仓接入：仍默认不读取独立私有仓内容；若要扫描代码来源，需用户指定具体路径、文件与用途。
- 接口版本：`0.1` 已冻结；任何不兼容字段变化升为 `0.2`，历史结果不得静默重算为新口径。
