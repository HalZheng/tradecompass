# 换机继续用的交接提示词

把下面整段复制到新电脑上的 WorkBuddy / 助手对话中。它不依赖当前会话历史。

```text
请接手 TradeCompass 公开工具树，先只读核对，不要立刻改代码。

背景：
- 仓库地址：https://github.com/HalZheng/tradecompass
- 工作分支：clean-main
- 干净 root commit：a6029addbd320c5b3420a87a8dcace4f9d6bbf9a
- 该分支是 allowlist 生成的干净公开工具树，策略闭源、工具开源；禁止引入策略规则源码、信号实现、策略参数、阈值、私有数据、真实持仓、券商对账单、提醒代码或 .workbuddy/ 目录。
- 旧 main 分支仍在远端且含旧历史，不要合并到 clean-main，也不要把含旧历史的仓库直接设为 public。

请先执行：
1. git clone --branch clean-main https://github.com/HalZheng/tradecompass tradecompass-public
2. 进入 tradecompass-public，检查 git status、git log -1、当前分支是否 clean-main。
3. 阅读 docs/HANDOFF.md、docs/DECISION.md、docs/PUBLISHING.md、docs/SPEC-OPEN-ETF-ENGINE-v0.1.md、docs/RELEASE-MANIFEST.json。
4. 建立 Python 3.12 虚拟环境，安装 .[dev,announcements]，复跑 pytest -q、ruff check src tests，并校验 docs/RELEASE-MANIFEST.json 与工作树文件哈希一致。
5. 汇报当前 Stage 5b 已完成内容、测试/静态检查结果、以及仓库中仍存在的未完成事项。

已完成边界：
- Stage 1/2：共享现金引擎、目标表撮合、腾讯/东财数据冻结、XSHG 日历、run/verify 离线复算。
- Stage 3a/3b/3c：公告事件核对、存续期折算持仓调整、本地 PDF/HTML 公告候选结构化。
- Stage 4：HMAC-SHA256 结果封条、verify-seal、延迟公开/聚合披露。
- Stage 5：公告候选来源核验，本地哈希 + 可信 HTTPS 主机 + 可选远端哈希比对。
- Stage 5b：官方公告索引发现，本地/HTTPS 索引、`{page}` 分页、代码/关键词过滤、可选下载并写来源哈希。
- PDF 解析为可选 [announcements] extra；结果封条不是非对称公钥签名；公告候选不自动写入回测输入；discover-announcements 只发现/下载链接，verify-announcement-source 只生成报告、不判断公告法律效力；prepare-public 不自动发布到云端。

后续候选任务，按优先级：
1. 公告自动发现：通用索引发现与 `{page}` 分页已完成（Stage 5b），站点专用适配器、跨站点分页差异与搜索入口仍待做。
2. 513100 等跨境 ETF 的时差、汇率、净值/IOPV、折溢价历史对齐。
3. 非对称公钥签名、密钥轮换/吊销、可信时间戳。
4. 多账户、盘中撮合、真实成交量参与率。

在任何改动之前，先说明计划；不要读取独立私有仓，除非我明确给出路径、文件和用途。
```

## 使用说明

- 如果新电脑使用 macOS/Linux，把 `.venv/Scripts/python` 改为 `.venv/bin/python`。
- 如果只想先检查，不运行可选依赖，可先安装 `.[dev]`，跳过 PDF 冒烟。
- 上面的 clean root commit 已写入实际值；clone 后可用 `git rev-list --max-parents=0 HEAD` 核对。
- 不要把本地 HMAC 密钥、真实目标表或私有研究文件上传到公开仓库。
