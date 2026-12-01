# 计划：2026-11-12_全文获取补齐

## 目的 / 大图景
提高自动总结的全文覆盖率，补齐 PDF 和开放版本检索，使失败可诊断、可重试。

## 背景与定位
11月11日31篇中23篇没有全文缓存；现有单篇流程收集 PDF 但不下载，有摘要时不查开放版本，旧摘要总结直接复用。

## 工作范围
来源缓存、开放版本发现、PDF/HTML 校验和提取、总结升级、仅获取来源的 CLI、测试及使用说明。

## 非目标
不改 iCloud 现有输出，不重跑生产总结，不更改全局环境，不自动使用浏览器账号或订阅凭据。

## 进度
- [x] 实现有预算的全文解析及失败诊断
- [x] 接入总结、缓存升级与定向重试命令
- [x] 测试、真实样本验证、文档与治理检查

## 计划中的工作
1. 补公开 PDF、开放仓储来源发现及身份校验。
2. 保存全文缓存及失败记录，限制请求数和负缓存有效期。
3. 新运行发现全文时升级摘要级总结，提供不写输出的定向补取命令。
4. 隔离验证最近样本，完成回归测试。

## 具体步骤
新解析器不调用模型或写私人输出；公开来源按 DOI 查找，PDF 校验后缓存；仅对已有摘要级总结检查可升级来源。

## 发现与意外
最近范围内缺缓存21篇隔离实测，新增获取2篇 arXiv 全文；其余多为出版社403、Semantic Scholar429或预印本检索未命中/超时。不能将403解释为收费，也不能保证自动获取全部。

## 决策记录
不把 HTTP 403 等同于付费；不把下载成功等同于正文有效；不承诺所有论文均能自动获取。

将缓存模块拆出并提取摘要来源选择、元数据故障处理，保持旧长函数预算不变；新增来源发现、获取、CLI职责后包总有效行数26363→26637（+274），仅同步此功能增长和 article_summaries 新增两行接入的模块预算708→710，不放宽函数长度或循环依赖规则。

## 结果与复盘
已完成代码修复与验证。最近范围内21篇缺全文论文在 tmp/fulltext-repair-baseline/live_all 隔离验证，2篇获得经过身份/正文校验的 arXiv 公开 PDF，19篇本次仍不可用（出版社403、索引限流429、arXiv超时/限流等，不能推断这些论文不存在公开版本）。普通无登录 Chromium 对 AGU 和 SWSC 的抽查同样403，因此没有增加无收益的浏览器依赖链路。

成功的两篇已写入项目 data 来源缓存（未覆盖已有缓存），21篇获取诊断已保存到 data/fulltext_attempts/。成功来源：
- 10.1029/2026JA035801：On the Curlometer Measurement of Field‐Aligned and Perpendicular Currents in Low Earth Orbit: Swarm Observations and Whole Geospace Simulations；https://arxiv.org/pdf/2604.18553；科学正文51695字符。
- 10.1051/0004-6361/202662666：Inferring dominant acceleration mechanisms using the longitudinal spread of solar particle intensities: 28 May 2021 event；https://arxiv.org/pdf/2610.41749；科学正文71527字符。

这些是公开副本，可能与出版终稿存在版本差异。新 fulltext CLI 在生产项目缓存复用验证2/2成功，不调用模型、不修改笔记。后续用户运行总结/周报时会升级这两篇摘要级笔记；本次没有重跑总结或更改 iCloud 输出，也未改变历史数据库记录或本机环境。仍缺全文的重点论文可用用户有权限下载的 PDF 做深读，随后总结会复用全文缓存。

验证后恢复了测试对两项候选标签产生的计数增量，保留任务开始前的标签资产。

## 验证
- 新增13项回归测试，覆盖 PDF/错误文件验证、有摘要时检索、Crossref故障、失败冷却/强制重试、arXiv身份匹配、摘要升级、LLM缓存失效及CLI不写输出。
- 定向旧/新测试105项通过；最终全量399 passed（42条依赖或既有弃用警告）。
- 默认 harness gate overall=ok，golden 3/3，harness audit 10/10，文档和计划校验无问题。
- doctor --consistency-only 无警告；entropy-check passed=True；git diff --check 通过。
- 最后缓存路径返回值微调后再跑全量399项通过；实际CLI全文缓存复用2/2。
- 日志：tmp/fulltext-repair-baseline/{default.txt,pytest-final.txt,entropy-final.txt,doctor.txt,live-all.txt,cli-cache-smoke.txt}。
