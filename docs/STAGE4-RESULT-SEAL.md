# Stage 4：结果封条与延迟公开工作流

- 日期：2026-11-27
- 状态：**已实现**
- 范围：对本地结果包生成 HMAC-SHA256 完整性封条，并按策略生成延迟公开目录。不发布到云端，不自动推送，不读取私有策略源码。

## 1. 边界

本阶段实现的是 **HMAC-SHA256 结果封条**，不是非对称公钥数字签名：

- 密钥文件由调用方本地提供，不写入仓库、不写入封条；
- `--key-id` 只是不透明标识，便于轮换和审计，不含密钥内容；
- 封条证明“持有同一密钥的人可校验结果哈希未被改动”，不提供公钥可分发的不可否认性；
- 不做密钥托管、轮换、吊销、时间戳服务或云端发布。

核心运行时不新增依赖：HMAC、SHA-256、JSON、日期解析均使用 Python 标准库。

## 2. 命令

```text
tradecompass seal-results \
  --results results/ \
  --key-file /local/private/hmac.key \
  --key-id KEY-2026Q4

tradecompass verify-seal \
  --results results/ \
  --key-file /local/private/hmac.key

tradecompass prepare-public \
  --results results/ \
  --policy release-policy.json \
  --as-of YYYY-MM-DD \
  --out public/
```

三个命令都完全离线。`seal-results` 与 `verify-seal` 使用同一个本地密钥文件；`prepare-public` 不需要密钥。

## 3. `RESULT-SEAL.json`

`seal-results` 写入结果目录中的 `RESULT-SEAL.json`，包含：

| 字段 | 含义 |
|---|---|
| `schema_version` | 当前 `0.1` |
| `seal_type` | 固定 `hmac-sha256` |
| `key_id` | 调用方提供的不透明密钥标识 |
| `engine_version` | 结果 manifest 中的引擎版本 |
| `data_manifest_sha256` | 冻结数据 manifest 哈希 |
| `targets_sha256` | 目标表哈希 |
| `result_manifest_sha256` | 结果 manifest 文件哈希 |
| `outputs` | 结果 manifest 中的输出文件名、字节数、SHA-256 |
| `signed_payload_sha256` | 规范化签名载荷的 SHA-256 |
| `seal` | HMAC-SHA256 十六进制摘要 |

封条不含时间戳、不含输入绝对路径、不含密钥内容；同一结果包与同一密钥可得到同一封条。

`verify-seal` 会依次校验：

1. 当前输出文件哈希与 `result_manifest.json` 一致；
2. 当前 `result_manifest.json` 哈希与封条一致；
3. 引擎版本、数据 manifest 哈希、目标表哈希一致；
4. 输出清单一致；
5. 用密钥重算 HMAC，并用常数时间比较。

任何篡改、换密钥、输出清单变化都会失败。

## 4. `release-policy.json`

必填字段：

| 字段 | 含义 |
|---|---|
| `schema_version` | 当前 `0.1` |
| `policy_id` | 不透明策略标识 |
| `visibility` | `private` / `aggregate_only` / `public` |
| `embargo_until` | `YYYY-MM-DD`，未到此日期一律 `withheld` |
| `public_files` | 希望发布的结果文件名白名单 |
| `aggregate_fields` | 允许出现在 `public-manifest.json` 的聚合指标名 |
| `allow_target_table` | 是否允许发布 `targets.csv`；默认必须显式设为 `false` |

工具只允许复制以下文件名：

```text
targets.csv
fills.csv
position-adjustments.csv
equity.csv
portfolio_state.csv
metrics.json
result_manifest.json
RESULT-SEAL.json
```

任何带路径分隔符、不在白名单内的名称都会被记录为 `withheld`，不会复制。即使策略把 `targets.csv` 放入 `public_files`，只要 `allow_target_table=false`，也会被扣留。

## 5. 公开状态

| `release_status` | 触发条件 | 输出 |
|---|---|---|
| `withheld` | `visibility=private` 或 `as_of < embargo_until` | 只写 `public-manifest.json`，不复制任何结果文件 |
| `aggregate_only` | 到期且 `visibility=aggregate_only` | 只写 `public-manifest.json`，其中含允许的聚合指标；不复制逐笔、目标表、组合状态 |
| `public` | 到期且 `visibility=public` | 复制白名单内且策略允许的文件 |

`public-manifest.json` 包含：

- `policy_id`、`visibility`、`embargo_until`、`as_of`、`release_status`；
- `engine_version`、`data_manifest_sha256`、`targets_sha256`、`result_manifest_sha256`；
- `published_files` 的相对路径、字节数、SHA-256；
- `withheld_files`；
- `aggregate_metrics`（仅 `aggregate_only` 时按字段白名单填充）。

它不含时间戳、绝对路径、密钥、私有仓名或策略源码。

## 6. 推荐发布流程

1. 用 `freeze-data` 与 `run` 生成结果包；
2. 用 `verify` 离线复算；
3. 用 `seal-results` 生成封条；
4. 结果包与密钥都保留在本地或受控存储；
5. 真样本外期间使用 `private` 或 `aggregate_only` 策略调用 `prepare-public`；
6. 到达 `embargo_until` 后，按批次决定是否公开订单/目标表；公开前再次 `verify-seal`；
7. 只发布 `public/` 目录，不发布整个 `results/` 目录。

## 7. 明确未做

- 非对称签名、公钥分发、证书链、时间戳服务；
- 自动发布到网站、对象存储或 git 远端；
- 密钥轮换/吊销审计日志；
- 加密结果包；
- 公告自动发现与原文核验；
- 跨境 ETF 对齐。

## 8. 本地冒烟记录

- 使用 Stage 3a 的本地结果包，封条输出 5 个原始结果文件；`seal-results` PASS，`verify-seal` PASS，篡改输出后测试返回失败。
- `prepare-public --as-of 2026-11-27`（未到 `embargo_until=2027-05-27`）：`release_status=withheld`，不复制 `metrics.json` / `fills.csv` / `targets.csv`。
- `prepare-public --as-of 2027-05-28`（到期后，`visibility=aggregate_only`）：`release_status=aggregate_only`，仅公开 `annualized_return` 与 `max_drawdown` 到 `public-manifest.json`，仍不复制逐笔、目标表和组合状态。
- 该冒烟只验证封条与发布裁剪链路，不验证任何策略优劣。
