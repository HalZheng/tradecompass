# Stage 3c：本地基金公告 PDF/HTML 自动结构化

- 日期：2026-11-27
- 状态：**已实现**
- 范围：从**本地**基金公告 PDF/HTML/TXT 抽取文本，生成公司行动候选表；不联网发现公告，不做 OCR，不自动把候选表写入回测 bundle。

## 1. 样本来源与口径

公开检索、网页核对与本地文件核对时间：**2026-11-27**；以下为非实时公开资料。

| 事件 | 来源与时间 | 用途 |
|---|---|---|
| `510300` 现金分红 | 华泰柏瑞基金官网分红公告 PDF，公告送出日 2026-01-12 | 验证 PDF 文本抽取与元/10份换算 |
| `518880` 上市前折算 | 华安基金官网折算结果公告，发布时间 2013-07-26 | 验证 HTML 类公告字段识别口径 |
| `515580` 存续期拆分 | 华泰柏瑞 515580 拆分公告 PDF 镜像，公告送出日 2021-10-20；**非一手镜像，需核实原文** | 验证 1:2 拆分、停牌日与取整规则的口径差异 |

一手/镜像链接：

- `https://www.huatai-pb.com/upload/pdf/1767950700103-20260109-172203-669.pdf`
- `https://huaan.com.cn/news/2013-07-25/175115_1.shtml`
- `https://pdf.dfcfw.com/pdf/H2_AN202110201523864521_1.pdf?1634722843000.pdf`

工具不内置这些数值。镜像来源必须由调用方在 `source_name` / `source_url` 中标注并人工核实原文。

## 2. 依赖边界

- HTML/TXT：仅用 Python 标准库 `html.parser` 与正则。
- PDF：可选依赖 `pdfplumber>=0.11,<1`，仅在 `[announcements]` extra 中声明；核心运行时不导入它。
- 许可证元数据：`pdfplumber` MIT classifier，`pdfminer.six` `License-Expression: MIT`；发布前仍需人工核上游 SPDX。
- 不做 OCR：扫描版 PDF、图片型公告、加密 PDF 无法保证抽取；缺字段会标记 `incomplete`，不会补造。

安装：

```text
pip install -e '.[announcements]'
```

## 3. 命令

```text
tradecompass parse-announcements \
  --input local-announcement.pdf \
  --out candidates/ \
  --source-name "华泰柏瑞基金官网分红公告" \
  --source-url "https://www.huatai-pb.com/upload/pdf/..." \
  --symbol 510300
```

参数：

- `--input`：本地 `.pdf` / `.html` / `.htm` / `.txt` 文件；
- `--out`：候选输出目录；
- `--source-name`、`--source-url`：调用方提供的一手公告来源，工具不猜测；
- `--symbol`：可选 6 位代码覆盖；不传时从正文抽取 `基金主代码` / `证券代码` / `二级市场交易代码`。

输出：

| 文件 | 含义 |
|---|---|
| `announcement-candidates.csv` | 单行候选表，字段兼容 `corporate_actions.csv` 并增加解析元数据 |
| `announcement-candidates.json` | 候选数量、来源哈希、状态、置信度、缺失字段与解析备注 |

输出不含时间戳，`parse-announcements` 完全离线。

## 4. 候选状态

| 状态 | 含义 |
|---|---|
| `complete` | 必需字段全部抽取到，但仍需人工核对原文与来源一手性 |
| `incomplete` | 有字段缺失或未经公告确认；`missing_fields` 明确列出 |
| `unsupported` | 未识别为现金分红、上市前折算或存续期拆分公告 |

`confidence` 只是“必需字段抽取覆盖率”，不是对公告真实性、一手性或投资含义的判断。`source_sha256` 用于追溯具体本地文件。

## 5. 支持的事件抽取

### 5.1 现金分红

抽取 `基金主代码`、`公告送出日期`、`分红方案（元/10份）`、`权益登记日`、`除息日`、`现金红利发放日`，并把 `元/10份` 换算为 `cash_per_share=元/份`。若公告写的是每份金额而不是每 10 份金额，候选会保留人工复核备注，不自动改写口径。

### 5.2 上市前份额折算

抽取 `折算日`、`变更登记日`、`上市交易日期`、`折算比例`、`折算前/后份额净值`。上市日常来自另一份上市交易公告书；本文件缺失时列为 `incomplete`，不补造。

### 5.3 存续期折算/拆分

抽取 `份额拆分日/折算日`、`拆分比例`、`取整方式`。`1:2` 映射为 `ratio_new_per_old=2`；`折算前份额 ÷ 100` 映射为 `0.01`。现金差额、折算后参考价和精确份额不由工具推断，缺失时标记 `incomplete`。

## 6. 人工复核流程

1. 对每份公告原文运行 `parse-announcements`。
2. 核对 `source_name` / `source_url` 是否为基金公司、交易所或监管机构一手来源；镜像需标“需核实原文”。
3. 只把 `complete` 且人工核对无误的候选，按 `corporate_actions.csv` 字段复制到公告事件表。
4. 对 `incomplete` 候选补齐 `rounding_mode`、`cash_in_lieu`、`post_conversion_close`、`listing_date` 等字段后再使用。
5. 运行 `freeze-data --corporate-actions` 生成冻结 bundle；解析器不直接调用回测引擎。

## 7. 明确未做

- 不自动下载公告，不自动发现 URL，不读取私有仓。
- 不解析扫描件、图片、验证码、加密 PDF。
- 不判断公告法律效力，不替代交易所/基金公司原文。
- 不自动修正缺字段，不把 `incomplete` 候选写入 `corporate_actions.csv`。
- 不把解析置信度当作策略信号。
- 不做跨境 ETF 对齐。
- 候选的本地/远端来源核验由 Stage 5 单独提供，见 `docs/STAGE5-ANNOUNCEMENT-SOURCE-VERIFICATION.md`。

## 8. 合成与本地冒烟

- 合成 HTML 测试覆盖现金分红完整候选、存续期拆分缺字段候选、CLI 输出与不支持文本不猜测。
- 本地官方分红公告 PDF 冒烟：验证 510300 公告送出日、登记/除息/发放日与元/10份换算；结果记录在本轮验收输出中。
- 合成 HTML 冒烟不引用真实持仓或策略参数。
- 本地官方 PDF 冒烟：华泰柏瑞 510300 2026-01-12 分红公告，本地解析时间 2026-11-27；抽取 `cash_dividend`、`announcement_date=2026-01-12`、`record_date=2026-01-16`、`ex_date=2026-01-19`、`cash_payment_date=2026-01-27`、`cash_per_share=0.123`，状态 `complete`、置信度 1.0、缺失字段为空；来源文件 SHA-256 写入候选 JSON。该结果仍要求人工核对一手来源原文。
