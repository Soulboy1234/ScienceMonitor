# 周报可靠性验收记录（2026-11-19）

本轮按 `2026-11-18_weekly_report_reliability` 计划实施。基线为已有未提交 provider/全文工作之上的 401 passed；工作区快照保存在本机 `tmp/weekly_reliability/initial.patch`。所有业务写入均使用隔离 STATE/OUTPUT/UI_STATE；私人 vault 未被重写，生产数据库只读用于提取公开论文元数据。

## 问题与可重复验证

| 问题 | 实际行为 | 长期回归证据 |
| --- | --- | --- |
| Q1 引用错配 | 显式编号整组拒绝；新结论逐条绑定稳定论文身份及代码持有片段；组外/伪造/无支持摘录拒绝，引用由代码渲染 | `test_weekly_reliability.py`、`test_report_evidence.py`；包含缓存、人工导入及最终渲染 |
| Q2 范围误收录 | 共用 include/exclude/uncertain 决策；排除在 hydrate/模型之前；历史数据保留，手动深读不收紧 | 固定 36 篇仅 JANUS 月球地质及 FRB 两篇排除，34 篇保留；JENI/行星磁层/地球电离层桥接正例 |
| Q3 重复失败 | 请求 URL 拒绝、服务范围连续拒绝冷却、429 Retry-After、有限瞬时重试及半开探测；显式 retry 不绕过服务边界 | `test_source_backoff.py`、`test_full_text_acquisition.py`；固定失败序列验证请求次数 |
| Q4 统计混淆 | 每论文结果互斥，来源和分析覆盖独立，真实请求/修复/复用/升级分别计数；未知 usage 保留 null | `test_run_events.py`、`test_weekly_integration.py`、真实面板记录 |
| Q5 状态失真 | 独立心跳、进度时间、操作时间及任务起点；run_id 防旧线程污染；ETA 缺样本保持估算中 | `test_config_ui.py`、`test_run_events.py`；面板实际等待与两轮任务 |
| Q6 内容质量 | 具体结果取自已有科学文本；不足明确标注；按论文身份去重；本期刊证据边界；太阳/地球极区消歧，未知仪器缩写须自身材料支持 | `test_report_content_quality.py`、`test_report_evidence.py`、`test_tag_review.py` |
| Q7 容量风险 | 保守 UTF-8 估计，实际消息/schema/输出预留；全部可用正文区间分块、缓存恢复、限长拒绝成功 | `test_analysis_capacity.py`、`test_llm.py`；真实 PDF 全覆盖及服务探针 |
| Q8 口径错误 | 窗口内文章数按唯一论文统计，新增入库另计 | `test_reporting.py`、`test_report_content_quality.py` |

测试路径均位于 `tests/`，可脱离运行态目录和私人输出执行。观察 fixture 注明真实报告提取或合成来源，未将渲染文本冒充原始模型响应。

## 固定输入回放

同一公开 36 篇身份、只读数据库摘要、相同配置，生产校验/缓存/渲染链配合确定性摘录模型替身。新旧范围对比独立于缓存收益：排除两篇无关论文，未调用其来源/模型，保留 34 篇，结果计数守恒。

| 场景 | 耗时 | 来源解析 | 单篇模型替身 | 周报区块模型替身 | 论文结果 |
| --- | --- | --- | --- | --- | --- |
| 冷缓存 | 7.608 秒 | 34 | 34 | 32 | 新建 34 |
| 热缓存 | 9.083 秒 | 0 | 0 | 0 | 复用 34 |

这些是无真实推理的管线开销，热缓存没有更快，不能宣称实际模型加速倍数。超容量周报按区块取证使冷调用增加；收益是证据边界及避免重做，不能把分块说成零成本。原观测的两篇无关工作共 48,242 token/约 96.2 秒只能作为独立历史浪费参考。

本机证据：`tmp/weekly_reliability/fixed_replay_v6.txt`、`fixed_replay_metrics.json`、`fixed_scope_decisions.json`；输入、运行事件、日期报告、latest 和 SQLite 均在隔离 `fixed_replay_v6_project`。模型配置指纹在 metrics 中。

## 真实全文与容量诊断

真实服务为 Ollama 0.40.16 / MLX、qwen3.8:27b-mxfp8，模型声明上下文 262144。探针请求 num_ctx=32768，实际返回 prompt_eval_count=96093，前/中/后已知标记均正确，done_reason=stop，203.961 秒，任务后模型列表为空。当前后端未复现截断；配置 num_ctx 不能据此当硬上限，也不能推广到所有后端。估计值明确不是精确 tokenizer，仍保留容量保护。

实际本地 PDF 经生产流程分析：ResNet 热层密度论文可用正文 43,460 字符、4 块；漠河极区对流论文 38,538 字符、12 块（9 个科学证据块及 3 个确认的参考文献/后记块）。区间并集全覆盖，必要块均成功，最终分析 complete；最终模型消费块证据，不伪称同时读过原全文。空证据仅允许程序确认的参考材料，科学块无证据失败并保留旧笔记。任务后模型释放。

原文抽查覆盖：CHAMP 2002–2010、35 层 ResNet、AE/SYM-H 驱动差异及泛化/归一化限制；漠河 FPI/LEMI018/SuperDARN/OMNI、410/505 m/s、184 km、45%→92%。漠河观测对流驱动与 OVATION-Prime 模拟的地磁极漂移背景分开描述。模型错误缩写 GRE 被拒绝，GRACE 来自原文，未建立 GRE→GRACE 全局别名。

本机证据：`ollama_diagnostic.json`、`real_eval_grounded.txt`、`real_eval_final.txt` 及 `real_project/state/data/analysis_manifests/`；最终真实案例 fixture 4/4 一致（两篇 summary + status）。配置、源文件与块哈希记录在 manifest；不提交 PDF 全文、缓存或私人路径。

## 实际面板与最终 gate

隔离配置面板通过真实表单提交两篇摘要论文，真实 Ollama 推理，来源 HTTP 固定为可重放的 403/429/无开放版本响应。关闭更新和摘要升级，开启复用，目标日期 2026-11-16；未访问生产输出。

| 场景 | 任务耗时 | 真实模型请求 | 来源请求 | 结果/来源 |
| --- | --- | --- | --- | --- |
| 冷运行 | 88.3 秒 | 3（单篇 2、周报 1） | 8 | 新建 2、仅摘要 2、失败 0 |
| 热运行 | 1.6 秒 | 0 | 0 | 复用 2、仅摘要 2、失败 0 |

冷运行采样到 18 个心跳值，操作切换后任务起点保持不变。仅摘要不被显示为完整原论文分析；两篇对已有摘要材料的分析覆盖 complete。429 限流 1、拒绝 3、冷却跳过 2 可见，未知 token 不伪造 0。冷运行模型阶段合计 86.793 秒、来源解析 0.012 秒、笔记写入 0.963 秒、索引 0.033 秒；周报综合 48.425 秒包含在模型阶段内，不能再次相加。固定失败来源的短耗时不代表真实网络下载表现。

总览表头修正后另一次面板热运行仍为 1.6 秒、零来源/模型请求。最终日期报告/latest/数据库正文一致，隔离输出全部 144 处内部链接存在，正文无裸 Paper N，结束时 /api/ps 无模型。运行中及终态截图已目视检查。

本机产物：`tmp/weekly_reliability/panel_final_metrics_before_table.json`、`panel_count_confirmation.json`、`panel_final_cold_samples.json`、`panel_integrity_final.json`、`panel_final_cold_running.png`、`panel_final_hot.png`；运行态位于 `panel_final_v2_project/`。

最终检查使用 Python 3.12.14：

- default harness：overall=ok，包含全量 **461 passed / 47 warnings / 34.55 秒**、Golden **3/3**、doctor、审计、计划和文档检查；warnings 为现有 Swig/utcnow 等弃用提示。
- UI harness：overall=ok，功能及视觉检查均通过。
- output harness：overall=ok，实际扫描 4 个业务 Markdown 文件，标签治理和内容标签审核无问题；另对索引和业务输出检查全部链接。
- 真实案例：隔离 PDF 完整分析后 fixture **4/4**，状态未降级；最终复跑命中已验证缓存。
- consistency doctor、entropy、harness-audit --no-write-report、git diff --check 均通过；预算未放宽。

详细日志位于 `tmp/weekly_reliability/harness_default_accepted.txt`、`ui_accepted.txt`、`output_accepted.txt`、`real_eval_final.txt`、`entropy_accepted.txt`、`doctor_final.txt`、`audit_final.txt`。运行态日志不作为可移植测试依赖。

## 基线更新理由

只更新经过逐项审核的文件，未批量自动接受失败输出：

- Golden article_summary：增加内容哈希保护的一句话结论/推荐元数据，保证冷热复用不丢字段。
- Golden daily_report：准确窗口计数、消除空泛推荐/趋势，证据不足时明确说明并链接原论文。
- 两篇真实 summary：正确表达分块覆盖，保存可复用字段，修正来源标签及无依据缩写；关键科学内容经原文抽查。两篇 status 和 deep_read golden 未更新。

文章缓存 `article_v8_grounded_coverage`、周报 `report_v10_evidence_extracts`、覆盖契约 `capacity-v3.1-fragment-envelope` 失效相关旧结果；无需清空全库缓存。复用与摘要升级默认均开启，CLI/UI 可分别控制；旧笔记未知覆盖明确为 unknown。

## 边界与后续

逐字证据护栏保证所给总结内的可追溯性，不能证明模型总结的全部科学真实性；更广泛语义评测仍保留在 Todo。参考文献自动识别是保守规则。新增运行事件可以拆分新任务的来源、模型、缓存及写出耗时，原 397.6 秒历史混合耗时缺少细事件，无法事后准确归因。

当前环境未提供 obsidian 相关 skill，使用项目自身 Markdown/索引/链接校验及隔离输出 gate 兜底。没有批量迁移历史笔记，没有发版、提交或推送；维护预算保持任务开始时内容，已有 pending 标签资产保留。

## 后续独立复核与修订

上述为上一轮验收历史。2026-11-19 独立边界复核发现 B1–B4，旧的全绿结果不能作为当前无缺陷结论；后续修复、自审和最终证据见 [周报可靠性后续修订验收](weekly_reliability_bugfix_validation.md)。
