# Stage 3b：存续期内份额折算自动调整持仓

- 日期：2026-11-27
- 状态：**已实现**
- 范围：在引擎执行前按官方公告比例调整持仓份额、可选现金差额、停牌日估值口径与逐项调整留痕。Stage 3b 不自动解析 PDF/HTML；本地候选抽取见 `docs/STAGE3C-ANNOUNCEMENT-PARSER.md`，不做跨境 ETF 对齐。

## 1. 公告口径核对

公开检索与网页核对时间：**2026-11-27**；资料为非实时公开信息。存续期折算存在多种公告口径，不能套用单一模板：

| 口径 | 一手/镜像来源与时间 | 关键字段 |
|---|---|---|
| 面值归一型 | 上交所公告页 `551800_20250918_7IPY.pdf`，折算基准日 2025-09-18 | 折算后份额 = 折算前份额 ÷ 100，截位法，不足 1 份归入基金资产 |
| 指数锚定型 | 证监会基金电子披露网站 `instanceid=497530`，华夏科创50ETF 公告送出日 2020-11-05 | 折算日 2020-11-09，折算比例公式 `(X/Y)/(I/1000)`，截位法 |
| 份额拆分型 | 天天基金网转载华泰柏瑞 515580 公告 PDF 镜像，公告送出日 2021-10-20；**非一手镜像，需核实原文** | 权益登记日 2021-10-28、份额拆分日 2021-10-29、比例 1:2、拆分日停牌 |

公开链接：

- `https://www.sse.com.cn/disclosure/fund/announcement/c/new/2025-09-18/551800_20250918_7IPY.pdf`
- `http://eid.csrc.gov.cn/fund/disclose/instance_show_pdf_id.do?instanceid=497530`
- `https://pdf.dfcfw.com/pdf/H2_AN202110201523864521_1.pdf?1634722843000.pdf`

工具不内置这些数值；它们只用于确认取整规则、停牌安排和“总资产不变”原则。存续期折算不等于分红，不派现金红利，不产生佣金或印花税。

## 2. `in_life_conversion` 事件类型

`corporate_actions.csv` 新增 `in_life_conversion`。必填字段：

| 字段 | 含义 |
|---|---|
| `symbol` | 6 位 ETF 代码 |
| `event_type` | 固定 `in_life_conversion` |
| `announcement_date` | 公告送出/发布日期 |
| `source_name` / `source_url` | 一手公告来源；镜像必须标明需核实原文 |
| `effective_date` | 份额折算/拆分生效日 |
| `ratio_new_per_old` | 1 份旧份额折合多少新份额；`>1` 为拆分，`<1` 为合并 |
| `rounding_mode` | `truncate`（截位）、`round_up`（上进位）、`exact`（需 `new_shares_override`） |
| `new_shares_override` | 精确分配时由登记/券商确认的折算后份额 |
| `cash_in_lieu` | 公告明确的现金差额；未填按 0，不自动估算 |
| `post_conversion_close` | 公告明确的折算后参考价；停牌无行情时可用，未填则按旧收盘价 ÷ 比例缩放，仅用于估值 |

约束：

- `announcement_date ≤ effective_date`；
- `ratio_new_per_old > 0`；
- `exact` 必须提供 `new_shares_override`；
- `cash_in_lieu` 与 `post_conversion_close` 不由工具猜测；
- 生效日不在冻结日历中时，映射到其后的第一个日历会话，并记录 `applied_date`。

## 3. 引擎处理顺序

在每日循环中，顺序固定：

1. 现金收益与已到发放日的分红结算；
2. **存续期折算调整持仓**；
3. 执行顺延卖单与当日目标表订单；
4. 记录权益登记日分红待结算；
5. 用不复权收盘价计算组合权益；
6. 输出组合状态与逐项调整记录。

折算调整规则：

- `shares_after = shares_before × ratio_new_per_old`，再按 `rounding_mode` 取整；
- `shares_delta`、`fractional_shares`、`new_shares_override` 全部留痕；
- `cash_in_lieu` 直接加入 `cash_available`，不产生成交、费用或税费；
- 份额按公告比例调整，不做整手向下取整；后续卖出仍按引擎原有整手规则；
- 若生效日有价格 bar，估值用该日不复权收盘价；
- 若生效日停牌且无价格 bar：优先用 `post_conversion_close`，否则用上一有效收盘价 ÷ 比例缩放，并标记 `scaled_prev_close`；缩放价只用于估值，不生成成交价；
- 数据质量标记变为 `conversion_adjusted_*`。

## 4. 输出文件

`freeze-data --corporate-actions` 新增：

| 文件 | 含义 |
|---|---|
| `share_conversions.csv` | 引擎读取的存续期折算事件；无事件时保留表头 |
| `corporate-action-checks.csv/json` | 增加 `in_life_conversion` 的前复权/折算调整回报核对 |

`run` 新增：

| 文件 | 含义 |
|---|---|
| `position-adjustments.csv` | 每次折算的份额前后、取整、现金差额、估值方法与公告来源 |

`result_manifest.json` 会纳入 `position-adjustments.csv`；`verify` 重算时一并比对，篡改会失败。

## 5. 核对逻辑

对 `in_life_conversion`：

1. 取生效日前一有价格交易日与生效日的不复权收盘价；
2. 计算 `conversion_adjusted_return = ex_close × ratio / prev_close - 1`；
3. 计算腾讯前复权同期 `qfq_return`；
4. 比较两者，容差 `0.002`；
5. 缺原始价格标记 `price_unavailable`，缺前复权价格标记 `qfq_unavailable`，不伪造。

腾讯前复权序列仍只是同源衍生诊断。公告字段来自结构化事件表，一手公告优先；镜像来源必须标记“需核实原文”。

## 6. 边界与风险

- 不自动解析公告 PDF/HTML；本地公告文本候选抽取见 Stage 3c，结构化表仍需人工核对。
- 不自动缩放跨折算日的目标表：外部策略若跨越折算日，必须按折算后份额口径生成 `targets.csv`。
- 不模拟融资融券、质押、约定购回、转融通、条件单失效等券商侧业务。
- 不处理分级基金下折；只处理常规 ETF 折算/拆分/合并。
- 不把折算当分红，不重复计入收益。
- 不因停牌补造成交价；缩放价仅用于估值。

## 7. 合成冒烟

Stage 3b 使用合成 1:2 拆分验证：100 份、比例 2、截断取整、`cash_in_lieu = 10`、折算后参考价 5。预期持仓变为 200 份、现金增加 10、`position-adjustments.csv` 留痕、`run`/`verify` PASS，篡改调整文件后 `verify` 失败。该冒烟不引用任何真实持仓或策略参数。
