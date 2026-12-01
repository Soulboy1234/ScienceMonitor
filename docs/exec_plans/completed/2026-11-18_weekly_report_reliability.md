# 计划：2026-11-18_周报证据一致性与运行可靠性优化

## 目的 / 大图景

依据 2026-11-18 的真实周报运行监测，逐步修复主题引用错配、监测范围误收录、全文重复失败请求、降级统计不足、进度与 ETA 失真、长文本容量风险及期刊分析质量问题。

最终目标是让周报的研究范围、证据、引用、统计和运行状态相互一致，并保持缓存复用、全文升级、模型释放和输出保护能力。运行成功不能替代内容验收。

本计划由用户要求落盘，供另一个对话中的 GPT 6.1 sol 或其他执行模型独立接手。计划编写轮只新增本文件并同步 GovernanceBoard，没有实施业务修复。执行者不需要读取原聊天记录。

## 背景与定位

### 接手入口与阅读顺序

1. 先按根目录 `AGENTS.md` 阅读 `README.md`、`ARCHITECTURE.md`、`PROJECT_CONFIG.md`、`docs/exec_plans/GovernanceBoard.md`、`PLANS.md`、`docs/README.md`。
2. 阅读本计划全部内容，再读 `docs/workflow_specs/source_of_truth_matrix.md`、`report_review_rules.md`、`llm_prompt_contracts.md`。
3. 阅读 `docs/exec_plans/completed/2026-11-18_provider_fulltext.md`，理解刚完成的 provider 全文输入策略，避免回退。
4. 按各步骤定位代码和测试。执行 gate 前读 `docs/user_guides/harness_governance_overview.md` 与 `release_checklist.md`；操作 Obsidian 语法前遵守 `agent_skill_usage.md`。

文中的源码路径均相对仓库根目录，以下用 `<project>` 表示；实现和测试不得硬编码本机路径。

### 真实运行基线

观察任务为本地操作面板重跑 2026-11-16 周报，窗口 2026-11-10 至 2026-11-16，先更新再生成，每来源上限 20，hydrate 开启。北京时间 2026-11-18 10:13:23 开始，10:28:28 完成。

| 指标 | 观测结果及口径 |
| --- | --- |
| 总耗时 | 905.8 秒；约 15 分 6 秒 |
| 抓取 | 24 个来源，254 条候选，去重保留 32 篇；32 不等于新增入库数 |
| 总结队列 | 36 篇窗口内论文，包含历史数据库记录；8 次单篇模型调用，新增笔记 7 篇，另有旧笔记重做 |
| 最终报告 | 36 篇、11 本期刊、4 篇推荐、4 组主题；未完成总结 0 |
| 来源状态 | 22 篇有“仅摘要”标记，14 篇无该标记；不能据此证明后者全部完成了完整正文分析 |
| 全文诊断 | 本轮变化的 24 份记录中，22 unavailable、2 available；直接网页全文及全文缓存另计 |
| 模型 | 单篇 8 次、周报 1 次，累计 150,533 token；当前 provider 为 ollama_api，模型 qwen3.8:27b-mxfp8 |
| 时间拆分 | 抓取约 126.8 秒，总结阶段约 717.1 秒，最后综合/写出/同步约 61.9 秒 |
| 单篇模型时间 | 约 319.5 秒；总结阶段其余约 397.6 秒混合来源补取、缓存和笔记处理，不能全部归因于下载 |
| 已通过能力 | 模板审核通过，50 处内部链接目标存在，数据库正文/日期周报/latest.md 一致；模型结束后释放 |

### 已确认问题与待验证风险

| ID | 优先级 | 问题及证据 | 对应步骤 |
| --- | --- | --- | --- |
| Q1 | P0 | 主题成员数组正确，正文仍引用组外论文；2/4 组发生 | S1、S5 |
| Q2 | P0 | 月球地质及 FRB 论文误收录，两篇消耗 48,242 token，约占单篇模型 token 的 34.9%，模型耗时约 96.2 秒 | S2 |
| Q3 | P1 | 22 份失败诊断重复出现出版社 403、Semantic Scholar 429；缺服务级退避 | S4 |
| Q4 | P1 | 抓取错误 0、总结未完成 0 未表达 22 篇仍仅摘要；复用/升级/模型调用混在一起 | S3、S4 |
| Q5 | P1 | 总结阶段按固定 80% 推导 ETA，曾预估总耗时约 158.5 秒；阶段变化但 message 仍为准备执行 | S3 |
| Q6 | P1 | 期刊分析套话、同篇多方向重复描述、Paper 编号未转换；太阳极区疑似误标为地球极光 | S5、S7 |
| Q7 | P1 风险 | 一次 input_tokens=33,749，配置上下文 32,768；没有确认实际截断 | S6 |
| Q8 | P1 | format_journal_section 用窗口总结数渲染“今日新增文章数”，统计名称不符实际口径 | S7 |

真实错配：

- “行星际环境”允许成员 `[1,2,3,14,17,30]`，正文引用 `Paper 33`（太阳26周预报）。
- “热层/风场”允许成员 `[11,18,21]`，正文引用 `Paper 25`（SuperDARN 风档案）和 `Paper 35`（等效风方法）。
- 负例 DOI：`10.5194/angeo-44-1331-2026`，JANUS 月球撞击坑形貌/矿物/地质研究，`operational` 误触发空间天气。
- 负例 DOI：`10.3847/1538-4357/aeb6a9`，FRB 中性氢吸收线研究，`scintillation` 被误当电离层闪烁。
- 正例边界：JUICE/JENI 磁层 ENA 成像、行星磁层、利用脉冲星探测地球电离层、月球任务引发电离层扰动，都不能被简单关键词黑名单误删。

### 原始证据与可移植性

本机证据位于 `tmp/weekly_observation/`：

- `observation_report.md`：完整监测报告。
- `metrics.json`、`events.jsonl`：汇总和约 3–5 秒采样事件，不能恢复所有极短阶段。
- `paper_mapping.json`：本轮数字编号对应论文，数字只在该次输入中有效。
- `selected_summaries.json`：笔记来源状态。
- `final_report.md`、`previous_report.md`：前后报告快照。

这些是运行态资料，不能成为测试长期依赖。S0 必须提取最小必要样例到受版本控制的 fixture；不要提交整个观察目录、私人路径或全文缓存。原始模型 payload 如未单独保存，应通过对应报告缓存和输入签名核实后提取，不能用错误编号随意匹配当前缓存。

如果观察目录已丢失，使用本节明确的成员集合、越界编号及负例构造标明来源的合成回归测试；从合法可用资料补回真实样例。缺失的真实性验证要列为待办，不可冒充已经回放了原始运行。

### 当前工作区与前置成果

编写本计划时存在大量未提交改动，包括全文获取新模块、Ollama 生命周期、provider 全文输入、配置与测试。当前工作树是执行基线，不能 reset、覆盖、自动 stash 或只基于旧 HEAD 工作。S0 应记录实际状态；本段不替代执行时检查。

此前 provider 全文任务记录了 401 项测试、golden 3/3、default harness 通过。这是历史结果，不是本计划的测试结果；执行时重新建立基线。

## 工作范围

按步骤增量修改，不要求为拆分而拆分现有模块。若新职责会明显增加热点文件复杂度，可新增小型模块并更新代码地图。

| 领域 | 主要入口 |
| --- | --- |
| 主题证据与 schema | `reporting_support.py`、`llm_contracts.py`、`llm.py`、`reporting.py`，均在 `src/sciencemonitor/` |
| 范围与主题 | `topics.py`、`pipeline.py`、`config/topics.json`；必要时 `models.py`、`config.py` |
| 运行事件与 UI | `article_summary_progress.py`、`article_summaries.py`、`pipeline.py`、`config_ui_report_jobs.py`、`config_ui_runtime.py`、`config_ui_support.py`、`ui_assets/` |
| 全文补取 | `article_fetch.py`、`full_text_acquisition.py`、`full_text_discovery.py`、`article_source_cache.py`、`http.py`、`full_text_cli.py` |
| 模型容量与诊断 | `llm.py`、`llm_api_support.py`、`llm_contracts.py`、`token_monitor.py`，必要时新增容量/分块模块 |
| 质量与标签 | `reporting.py`、`reporting_template.py`、`article_summary_text.py`，按根因涉及 `tags.py`、`tag_review.py`、`config/focus_tags.json` 及正式标签人工入口 |
| 测试与治理 | `tests/`、最小 fixtures、`evals/`、必要模板及 workflow specs、配置同步块、代码地图、GovernanceBoard、本计划 |

## 非目标

- 不默认重写私人 Obsidian 输出、删除历史论文/笔记或批量迁移全部旧文档。
- 不替换数据库、任务调度框架、provider，也不引入消息队列或多个本地模型并行推理。
- 不把“优化”理解为静默丢弃正文；非 Codex 完整正文原则保持。
- 不把失败回退变成规则生成科学结论；回退只复用已有证据，缺失时明确说明不足。
- 不通过清空全部缓存、放宽熵预算、更新错误 golden/fixture 来消除失败。
- 不自动发版、打 tag、推送提交。本计划完成与正式版本发布分开。

## 进度

- [x] S0 固化工作区基线与最小失败样例，记录现有测试状态。
- [x] S1 拦截主题正文显式越界引用，覆盖缓存/人工中转/渲染入口。
- [x] S2 统一范围判定，修复误收录并保护空间物理正例。
- [x] S3 建立运行事件、互斥结果计数、心跳和剩余工作 ETA。
- [x] S4 实现服务级退避、结构化来源诊断与明确的复用/升级选项。
- [x] S5 完成逐条结论证据绑定、代码生成引用与旧缓存兼容。
- [x] S6 完成上下文诊断与容量感知的完整正文处理、块级恢复。
- [x] S7 修复期刊分析套话、重复、引用边界、标签消歧与统计名称。
- [x] S8 完成隔离回放、实际面板验收、所需 gate、文档同步及归档。

### 交接状态

- 当前状态：S0–S8 全部完成，已验收并归档。
- 下一步：无需继续本计划；扩大语义评测及首轮分块成本优化保留在 Todo，正式发版另按 release_checklist。
- 执行规则：每步验收通过才勾选；同一对话能继续时按顺序继续，不因完成一个小补丁就结束整项任务。
- 跨对话恢复：先看进度、本段及下面记录表，不重复已验证步骤；新增改动或失败会影响已通过步骤时再回归。
- 必要验证若依赖不可用服务或人工判断，明确记录阻塞范围，继续不依赖它的工作；未验证项不得勾选为完成。

| 步骤/日期 | 改动摘要与关键文件 | 验证命令/结果/证据路径 | 剩余问题与下一步 |
| --- | --- | --- | --- |
| S3–S8 / 2026-11-19 | 完成事件/退避/证据/容量/质量；真实 PDF、固定回放、面板冷/热及全部 gate；修复计时起点与总览计数口径 | 461 passed；golden 3/3；real fixture 4/4；default/UI/output ok；验收记录汇总 | 全部完成，归档；后续语义扩样不阻塞本计划 |
| S3 初步实现 / 2026-11-18 | RunEvents 记录 run_id/序号/单调耗时/互斥结果/来源/覆盖及动作；UI 5秒心跳，run_id 写保护、原子状态写；删除固定百分比 ETA，低样本估算中 | 新增 run_events 回归及 UI/总结/pipeline：104 passed；s3_green.txt | 在 S4/S6 后补充分源状态及完整覆盖计数；S8 面板实际验收 |
| S1 / 2026-11-18 | 新增显式引用语法解析、局部主题拒绝及结构化诊断；缓存重校验，人工导入拒绝错误响应；直接渲染防绕过 | s1_red.txt 复现，s1_green.txt 104 passed；新增人工导入回归待整体验证 | S5 补语义及证据片段 |
| S2 / 2026-11-18 | monitor_scope 共享 include/exclude/uncertain 决策；移除闪烁裸词强锚点；新抓取明确排除发生在 hydrate 前；历史业务读取共用，不删除数据 | s2_red.txt 复现，s2_green.txt 51 passed；真实 JANUS/FRB 排除、JENI/行星磁层/电离层桥接保留 | 固定 36 集合在 S8 再核对 |
| S0 / 2026-11-18 | 保留全部已有改动；差异快照 tmp/weekly_reliability/initial.patch；真实报告提取及合成 fixture 已落 tests/fixtures/weekly_report_reliability | 全量基线 401 passed, 42 warnings, 35.86s；tmp/weekly_reliability/baseline_pytest.txt；路径已核实 | S1 开始 |
| 计划创建 / 2026-11-18 | 本计划及 GovernanceBoard；未改业务代码 | 文档检查结果见“验证” | 从 S0 开始 |

## 计划中的工作

1. 固化本次缺陷，先修引用与范围两项 P0。
2. 补运行可观测性，再优化全文请求和 ETA。
3. 从显式编号检查升级到逐条结论证据绑定。
4. 验证本地模型上下文语义，完成超长正文分块覆盖与恢复。
5. 校准期刊分析和标签，完成离线/在线分层验收及文档收口。

## 具体步骤

### S0：建立基线与可复现样例

1. 在仓库根目录读取 `git status --short`、`git diff --stat`，确认未提交新模块已包含在工作基线中。不要自动提交其他任务改动。
2. 核对真实 `data_root`、`log_root`、`config_ui_state_path` 的解析；原监测中的面板使用 Application Support 下状态，仓库 `log/config_ui_state.json` 是历史文件。
3. 创建精简的 fixture 目录，建议 `tests/fixtures/weekly_report_reliability/`，存放编号映射必要字段、两组错误响应、范围正负例及来源失败序列。注明实际提取或合成来源。
4. 不把后续修复后的输出当作缺陷输入；保留错误 payload 供回归。保留最少文本，不纳入私人笔记全文、密钥、绝对输出路径。
5. 运行相关现有测试及全量基线，区分已有失败和新增失败。S1–S7 各步先补对应失败测试再实施行为修改。

完成条件：测试可脱离 `tmp/weekly_observation`、网络和私人 vault 运行；真实/合成样例身份清楚，基线状态已记录。其他步骤不应因无法找回某个原始缓存而完全停止。

### S1：确定性引用修复

入口：`reporting_support.py::validate_report_topic_memberships`、`report_topic_memberships`，`llm.py::analyze_report`，`reporting.py::format_topic_section`，自动与人工周报 prompt/schema。

1. 保留成员数组检查，新增正文显式论文引用解析。至少支持 `Paper 33`、`论文 33`、约定的多编号列表形式；带论文引用前缀的范围写法应正确展开或明确拒绝。
2. 普通年份、数值、仪器编号不能被当作论文编号。未知编号、组外编号、引用语法异常产生结构化问题记录。
3. 拒绝整个违规主题分析，不能仅删编号保留错误结论；其他合格主题继续使用。
4. 回退仅使用同组已有可用总结。无可靠结论时明确说明证据不足，列出本组论文，不能根据标签拼造结果。
5. 将检查复用于新响应、缓存命中、人工导入及最终渲染路径。最后一道渲染校验用于防止直接构造 ReportAnalysis 等入口绕过。
6. 记录校验版本、允许成员、越界成员及回退状态；异常不要静默吞掉。此步优先局部回退，不新增无限模型重试。

测试：本次两组 payload；成员正确但正文越界；未知/重复成员；合法正文；年份不误报；缓存命中和人工导入；一个主题失败不影响其他主题；回退没有合格总结。

完成条件：两组已知错误均被拦截，所有入口规则一致，不重跑全部单篇总结。此步只保证显式引用一致，不能声称已解决无编号语义借用；后者由 S5 继续处理。

### S2：统一研究范围判定

入口：`topics.py::TopicClassifier`、`outside_monitor_scope`、`pipeline.py` 抓取筛选、`generate_article_summary_results` 与 `_missing_source_rows_for_report`，`config/topics.json`。

1. 将研究对象判定、物理语境/应用桥接、细分主题匹配分开。形成共用决策结果：`include/exclude/uncertain`、`reason_codes`、`matched_evidence`、`rule_version`。
2. `operational`、`prediction`、`scintillation`、`polar` 等弱词不能单独建立领域相关性；从强锚点或独立触发规则中移除其歧义用法，改为领域词组或局部语境联合条件。
3. 区分星际/电离层闪烁、太阳极区/地球极光、月球地质/任务引发电离层扰动。否定或背景提及不能自动当成研究对象证据。
4. `full/topic_filter/watchlist` 可以有不同保留策略，但明确 exclude 均须生效。uncertain 先补摘要/元数据，之后按有记录的策略决策，不永久丢弃潜在相关论文。
5. 同一决策核心用于新抓取与历史数据库的本次业务读取；排除发生在昂贵全文分析前，统计及 missing-source 列表也使用同一成员集合。
6. 不删除原数据库和旧笔记；手动深读不受常规监测范围收紧影响。保留对相关 AI 论文深读的支持。

测试：两篇真实负例；JENI、火星磁层、GNSS 闪烁、卫星阻力正例；lunar/FRB/pulsar 但有地球电离层研究桥接的正例；缺摘要；full 来源；历史数据库入口；历史记录保留；手动深读可继续使用。

完成条件：本次两个负例不进入总结/周报，正例不回退，判定可解释。固定集合若仅排除两篇应为 34 篇；若还有变化，逐篇说明，不能硬编码 34 或 DOI 黑名单作为通用实现。

### S3：运行事件、计数与进度反馈

入口：`article_summary_progress.py`、`article_summaries.py`、`pipeline.py`、`config_ui_report_jobs.py`、`config_ui_runtime.py`、`config_ui_support.py` 和相关前端。

1. 沿用 progress_callback，添加 `run_id/event_seq/stage/paper_id或source_id/operation/status/started_at/duration_ms/reason_code`。统一 CLI、UI 和日志口径，不引入新调度系统。
2. 明确操作：复用笔记、查缓存、补来源、模型分析、全文升级、校验修复、渲染写入、索引同步。每个长操作有开始与结束/失败事件。
3. 分离三类统计：
   - 最终结果（每篇互斥）：复用、新建、更新、失败；尚未结束的条目单独计 pending。
   - 最终来源：全文、仅摘要、缺材料、未知；另记 analysis_coverage，避免“有全文”被解释为“完整分析成功”。
   - 本轮动作（可重叠）：补取尝试数、全文升级数、模型调用/修复数、来源请求数。
4. 计数以论文身份及事件去重；重试不能重复增加已完成论文数。示例“补取失败后复用旧摘要”应同时表达复用、摘要及发生过补取。
5. 添加约 5 秒心跳，区分 `heartbeat_at` 与 `last_progress_at`；采用 run_id 隔离旧线程，结束/暂停/异常时停止。沿用现有状态锁，使用安全写入避免半个 JSON；不让心跳覆盖终态。
6. 复用 `_live_report_job` 已有实时 elapsed 逻辑。操作耗时用单调时钟，展示时间使用明确时区。UI 正确更新阶段 message；不因 elapsed 增长就声称业务取得进展。
7. 用本地笔记/缓存/冷却状态规划预计工作量，规划本身不发网络请求。ETA 累加剩余抓取、补取、模型及综合/输出的预计工作；按 provider/model/操作类型/输入规模使用历史与当次样本，样本不足显示“估算中”。
8. 返回剩余时间范围及样本可信度；不使用 summary_generation=80% 等固定百分比。对尚未确定来源的条目保留不确定范围，随实际操作更新。
9. 最终 UI 展示成功与降级并存的状态，例如“已完成，22 篇仅摘要”，不要把全文可用性归入期刊抓取错误。

测试：模拟时钟下长时间无事件、心跳停止、旧 run_id 写入、重试去重、冷热缓存、未知证据状态、终态计数守恒；UI 结构/功能测试覆盖新增字段且兼容旧状态文件。

完成条件：任一长等待可定位阶段，计数口径守恒，不再用固定百分比虚构 ETA，CLI/UI 可关联到同一 run_id。历史信息不足时允许 unknown，不伪造全文成功。

### S4：全文服务退避与复用策略

入口：`article_fetch.py::resolve_summary_source_material/fetch_article_page_snapshot`、`full_text_acquisition.py::_search/acquire_full_text/can_upgrade_summary`、`full_text_discovery.py`、`http.py`、`full_text_cli.py`。

1. 保留成功缓存及现有论文级 24 小时失败冷却，新增共享于同批任务的服务级退避。建议首版不跨进程持久化服务熔断；如需要持久化，记录失效与并发策略并测试。
2. 服务键至少区分服务/主机及有意义的访问范围；不能把某个 PDF 路径的拒绝扩大为所有同域资源拒绝。API 429 与出版社页面 403 分别处理。
3. 429 优先遵守 Retry-After（秒或 HTTP 日期）；缺失时用有上限的指数退避。403 先缓存 URL 级失败，连续多条同范围一致拒绝才进入短冷却。404 不封禁服务，超时/5xx 有限重试。
4. 冷却期跳过该服务，继续其他公开来源；有摘要/旧笔记时明确降级，不为一个服务让整批长时间 sleep。半开探测限制请求数，避免全部论文同时重试。
5. 覆盖前置元数据/出版社阶段及开放版本发现阶段的相关策略；保留阶段预算，并报告总耗时。当前 40 秒只限制开放版本发现，不能宣称整篇 40 秒硬上限。若实现总体截止时间，需覆盖读取正文阶段并用测试验证。
6. 来源退避不得影响模型 API 重试。HTTP 单次超时改为请求参数或独立客户端，不新增对共享 http.timeout 的并发修改；首轮保持串行即可。
7. 结构化诊断包含 provider/host/operation/http_status/reason_code/elapsed_ms/retry_after/outcome；区分 no_open_copy/rate_limited/access_denied/invalid_document/budget_exhausted/skipped_cooldown。
8. `--retry` 可跳过论文级冷却，但不绕过服务明确 Retry-After；成功缓存仍复用，fulltext 仍不调用模型、不写 vault。
9. 在总结执行参数与 UI 中分开“复用已生成总结”和“尝试升级摘要总结”，默认保留现有自动升级行为。两个选项的组合语义明确，CLI/UI 一致，并覆盖旧配置缺字段的兼容默认值。
10. 新日常配置通过 PROJECT_CONFIG.md 同步入口及 config.py 落地；只配置有实际必要的参数，不为每个内部实现常量增加表单。记录冷却期间的用户可见原因。

测试：使用假时钟/HTTP，首篇 429 后批内不重复请求；Retry-After 两种形式；冷却后半开；单篇 403 不误封服务；404/超时；其他来源成功；强制重试边界；旧诊断兼容；补取失败保留旧总结；fulltext 无输出副作用。

完成条件：重复失败请求在固定回放中显著减少且符合精确请求次数断言，来源不可用原因准确，复用/升级可理解。不要以全文成功率必须达到某比例作为硬条件，公开来源可用性不由程序保证。

### S5：逐条结论绑定证据，统一引用渲染

依赖 S1、S2。入口：reporting_support、llm_contracts、llm、reporting，以及人工中转兼容链路。

1. 建立稳定 paper_id：优先规范化 DOI，无 DOI 时复用已有 fingerprint；同一论文缺 DOI 后补 DOI 时需有兼容映射，不能简单造成重复身份。编号只是本次显示序号。
2. 为输入的单篇总结划分可引用片段，分配 fragment_id，包含真实文本及必要来源边界。ID 由代码分配，模型不能新增片段。
3. 将主题 payload 改为逐条 claims。推荐概念结构如下，最终命名可适配现有 dataclass/schema，但必须保留语义：

   ```json
   {
     "topic_id": "stable_topic_id",
     "member_ids": ["paper_a", "paper_b"],
     "claims": [
       {"text": "具体结论", "evidence": [{"paper_id": "paper_a", "fragment_id": "result_1"}]}
     ]
   }
   ```

4. 校验主题身份、成员、claim 非空、evidence 非空、paper/fragment 存在且属于当前组。使用原始片段查证，不接受模型自己生成的“证据摘录”作为唯一验证依据。
5. 区分主题全部成员与具体结论的实际证据；代码生成作者短名和链接，检查引用落在允许成员，正式正文无裸露 Paper N。
6. 逐步把同一证据契约用于期刊分析、研究偏好及启发等带引用字段，覆盖本次报告正式正文的全部 Paper N；不只转换主题块中的编号。
7. 结构合法不能证明语义蕴含。增加“编号合法但结论借用其他组”的真实/合成样例，审查事实是否由片段支持；必要时对失败主题发起至多一次只含同组材料的修复请求，仍失败则退回可靠单篇片段。
8. 保留 S1 作为旧 payload 兼容防线；版本化 report schema/cache/prompt，缓存命中仍验证。旧缓存不能无校验强转新结构，也不应清空无关文章缓存。
9. 人工中转请求/导入提示兼容错误要明确；不能因 schema 升级让旧人工响应静默丢失。

测试：输入重排序、同名论文、无 DOI、成员越界、伪造片段、合法编号错误语义、局部修复失败、旧缓存、人工响应、渲染链接；真实样例抽查并记录结论与支持片段对照。

完成条件：每条新主题结论有可追踪证据，正式报告引用可解析且不跨允许集合，语义抽查通过；不能只靠 IDs 合法就宣布科学内容全部正确。

### S6：模型容量诊断与完整正文分块

依赖 S3，分 S6a、S6b 交付。入口：llm_api_support、llm、llm_contracts、token_monitor，必要时抽出专门容量及分块模块。

#### S6a：先核实实际行为并保留失败诊断

1. 记录 provider/model、可获得的模型版本、num_ctx/num_predict、正文字符数与哈希、完整消息 token 估计及估计方法、服务实际 usage、done_reason、耗时和修复次数。
2. 当前解析成功后才返回 usage 的路径应调整，使空输出、解析失败、达到输出长度限制仍保存已取得的响应元信息；失败且没有 usage 时记录 unknown，不能记成真实消耗 0。
3. 元信息应从结构化响应传到日志，不能把字符串 done_reason 强行塞进仅 int 的 usage 归一化后丢失；保持既有 token 统计字段兼容。
4. 在隔离环境记录当前 Ollama 版本及有效模型上下文，用前/中/后有已知内容的长文本诊断服务行为；结合响应及可用日志判断，不把回答错误直接等同于截断。
5. 报告确认、未确认及未知项。即使本次未复现截断，仍完成 S6b 的容量处理，避免未来全文无保护超限。

#### S6b：容量感知、全文覆盖与恢复

1. 容量预算覆盖系统提示、schema、正文、输出预留和安全余量。优先使用可用且验证过的 tokenizer；无可靠 tokenizer 时明确估计方法、保守余量和不确定性，不伪称精确计数。
2. 能容纳时完整正文直接分析；超出可靠容量时按章节/段落切块，超长单段继续切分。每块附带 paper_id、section、文本偏移或页码及内容哈希。
3. 全部可用正文区间都进入至少一个成功块分析；允许少量重叠，但覆盖率按区间并集计算。保留块清单及完成状态，不只统计块数。
4. 块输出提取方法、事实、结果、限制和来源位置，最终汇总消费全部块的证据；证据仍超长时分层汇总，保留溯源，明确这并非单次请求同时看到全部原文。
5. 块级缓存键包含模型/分析签名、正文与块哈希、分块/契约版本。来源改变后不复用错误块；失败恢复只重跑缺失/失效块。
6. 任一必要块失败时保留旧可用总结或标记未完成，不能替换为“完整全文分析成功”。区分 source_available 与 analysis_coverage，不把拿到 PDF 当作完整分析。
7. 输出因长度限制终止时，即使 JSON 可解析也不能直接当作完整成功；使用有界修复或明确失败。不无限增加输出 token 或 num_ctx。
8. provider=codex_local 继续现有省 token 压缩；其他自动 provider 保留完整可用正文策略。当前 Ollama 深读多阶段/重试同样遵守容量策略；人工中转材料完整性兼容保留。
9. 下载大小、80 页等获取约束是来源边界，不因本步自动取消；要表达“完整可用正文”，不能声称未获取内容也已读完。

测试：短文直送、长文分块、超长单段、末尾关键事实、中段事实、区间全覆盖、重复重叠去重、单块失败恢复、正文改变缓存失效、输出限长、Codex 差异、旧笔记保留、批任务最终释放。

完成条件：容量诊断证据已记录，全部成功路径具备输入覆盖与输出完成性记录；失败路径不静默截取或伪报成功。真实 Ollama 服务不可用时可以完成离线测试，但真实验证必须保持待办。

### S7：期刊分析、标签与统计语义

依赖 S2、S5，复用 S3 统计。入口：reporting.py 的期刊/推荐/主题回退、reporting_template.py、article_summary_text.py、标签执行层及资产。

1. 统一“报告可用结论”选择：优先合格 one_sentence；空泛时从已有正文选取对象与结果明确的完整句；无法可靠提取则说明现有总结不足并给链接。不得用标签补造科学事实。
2. 同时检查新生成结果和历史总结复用，避免只改 prompt 而旧套话继续进入报告。针对“利用相关数据分析了……变化特征”“建议结合原标题和摘要确认”等真实例子补测试；规则避免误伤具体科学陈述。
3. 期刊分析按论文身份去重；一篇多主题可保留多标签，但不重复描述同一发现。单篇不声称形成期刊趋势；共同结论不足就分别列具体发现。
4. 期刊分析证据只能来自该期刊允许成员，使用 S5 的校验与引用渲染；不要只给一个 journal label 就放行自由文本。
5. 将基于窗口总结数的“今日新增文章数”改为“窗口内文章数”等准确名称。新增入库数若展示必须来自更新阶段独立统计；report-only 模式无此信息时不能伪造。
6. 追踪太阳极区误标根因，分别验证模型标签、别名、模式与归一化过程，修实际产生错误的层。新增 canonical 标签需先更新 formal_tags.md，再按现有工具同步机器资产；不只改展示字符串。
7. 动态规则放 Python 审核层，展示结构变更才调整模板，更新 report_review_rules 与相关 guides。若需刷新 golden，先确认变化正确并记录原因，不能批量接受现有错误输出。

测试：旧套话字段、新具体结论、无可靠材料、同篇多标签、期刊证据越界、窗口内与新增口径、太阳极区/地球极光正反例、摘要证据不能写成全文支持。

完成条件：本次可复现套话与重复消除，科学证据不足时表述明确，统计和标签正确，正式正文引用可解析。

### S8：集成验收、文档与归档

1. 在隔离输出与运行态中回放固定论文集合，保存输入身份、配置/模型/规则版本、请求序列、输出与检查结果。使用项目实际支持的路径覆盖机制，并先验证解析结果。
2. 分开运行冷缓存、热缓存和固定网络失败场景。固定场景验退避精确次数、计数守恒、无无关模型调用；真实网络场景只记录可用性，不以偶然网络波动判定性能退化。
3. 冷缓存比较固定输入/同模型/同来源响应；热缓存比较固定输入及已完成笔记。不要拿旧冷缓存与新热缓存比较。S2 改变论文集合时另列“排除无关工作”收益，不能混为相同工作量的加速。
4. 用新增事件拆分原约 397.6 秒混合耗时，之后再确定优化目标。本计划不预设 15 分钟必须降到某个时长。
5. 启动隔离配置面板完成一次端到端周报任务，检查阶段 message、长等待心跳、计数、来源降级、引用、输出一致性和最终释放。UI 对应功能/视觉 gate 必须通过；不要用生产 vault 做默认测试。
6. 校验日期报告、latest.md、数据库正文一致，链接全部可解析，模型无意外常驻；保持显式常驻配置的原有语义。
7. 按“验证”运行所需检查。测试失败先区分新回归与基线失败，不能静默跳过；已有失败若阻止结论仍须说明。
8. 同步 README、必要配置同步块、source_of_truth_matrix、ARCHITECTURE/AGENTS（职责变化时）、workflow specs、代码地图和相关 runbook。避免扩写不相关长期债务。
9. 回看 Todo/tech_debt_tracker，将本轮实际完成的对应事项更新；不因只完成部分质量治理而把宽泛历史事项全部关闭。
10. 全部完成后补结果、证据和残留问题，将本计划移到 completed，并同步 GovernanceBoard。仅当明确接受的非阻塞后续项有独立记录时才能移出；S0–S8 核心未完成不得提前归档。

完成条件：下方最终验收表全部有证据。未执行正式发版无需打 tag；将来发版仍按 release_checklist 重新核对。

## 发现与意外

- S6a：真实 Ollama 0.40.16 / MLX / qwen3.8:27b-mxfp8，模型声明上下文 262144；请求 num_ctx=32768 的探针返回 prompt_eval_count=96093，前/中/后标记均正确，done_reason=stop、结束模型列表为空。未复现截断；不能把配置值当此后端硬上限，也不推断所有版本都完整接收。
- S8：固定 36 篇在只读数据库中全部匹配，共享范围决策仅排除索引6/7，保留34篇。
- S8：首次真实面板（隔离项目、真实两篇摘要、真实模型，来源 HTTP 固定失败）成功，97.9秒、单篇2次/周报1次、2篇仅摘要、互斥结果守恒，heartbeat与last_progress分开。产物与截图在 tmp/weekly_reliability/panel_*。
- S8：输出 gate 首次因 report 标签审查取报告开头语境而误删正确标签；修复后非空输出扫描4文件 overall=ok。全部新模块纳入同一熵预算，不增加限额。

- S0：默认 data/log 在仓库，UI 状态可独立覆盖；原面板使用外部运行态，因此隔离回放必须显式覆盖 STATE/OUTPUT/UI_STATE 并核对。真实主题文本从 final_report 提取，未声称找回原始模型 payload。

- 2026-11-18：现有校验只核对 topic_insights.paper_indices，正文越界可绕过；缓存读取已调用该校验，可直接扩展复用。
- 2026-11-18：UI 的 `_live_report_job` 已在读取时更新 elapsed，不能将观察到状态文件停滞理解为完全没有实时计时。应补心跳/事件/ETA，不重复实现已有功能。
- 2026-11-18：现有 source discovery 的 40 秒预算不含 Crossref 与出版社前置阶段；共享 http.timeout 的可变状态不适合作为未来并发设计。
- 2026-11-18：期刊“今日新增”字段取窗口内总结数量，需修口径。
- 2026-11-18：33,749 与 32,768 的差异是风险线索，不是截断证据；源码不主动截取也不等于服务完整接收。
- 执行者在此追加新发现、复现条件、影响步骤和处理结果，不删除仍未关闭的问题。

- 2026-11-19：真实全文发现模型缩写 GRE 缺正文依据，新增未知仪器缩写边界检查，保留 canonical/别名正常归一化；真实 fixture 仅在原文核对后更新。
- 2026-11-19：面板实际运行发现操作 started_at 覆盖任务起点，已红测复现并分离 operation_started_at；最终验收重跑。

- 2026-11-19：最终产物抽查发现周报信息表头仍叫新增文章数，补红测后同步修正生成器、审核层及已审核 golden；避免仅改期刊区块而保留总览歧义。

## 决策记录

- 实施：新证据契约首版采用逐字摘录结论；原片段由代码分配 ID，拒绝只有合法 ID 但不受原文片段支持的改写。语义合法性范围是给定单篇总结，仍需对论文来源做抽查。
- 实施：单次周报材料超预算时按主题/期刊/区块分批取证，成员集合由代码指定；各批仅返回受支持结论，不把截取后的单次请求伪称为全输入。
- 实施：清理无生产调用的深读 v1 路径和 Ollama helper 中不可达的 Codex 截取分支。Codex 正常文章 prompt 的压缩策略保留。为降低控制面重复，静态配置说明与深读提示词移入 config/templates，缺省机器配置移入 config/defaults；Python 保留参数、schema、动态逻辑和验证。此 source of truth 调整必须同步矩阵、AGENTS、架构及代码地图；预算文件不修改。
- 实施：周报标签审查改为使用对应推荐条目的链接笔记/本条材料，避免用报告开头或其他论文替该条提供证据。旧测试样例补上其本应拥有的本条科学证据，不放宽审核。

- 2026-11-18：先做确定性 P0 修复，再推进证据契约与容量处理，保证每批可审阅和验证。
- 2026-11-18：非 Codex 保持完整可用正文；容量分块覆盖全部正文，不以成本为由裁剪。Codex 压缩策略保持。
- 2026-11-18：统计区分论文结果、来源状态、实际动作；API 成功和来源可用均不等于分析完整。
- 2026-11-18：不删除历史记录和笔记；旧缓存验证/版本化，新增字段向后兼容；不全库清缓存。
- 2026-11-18：结构化证据是可追溯性护栏，不宣称能自动证明全部科学结论；固定样例与语义抽查补足。
- 2026-11-18：本计划不授权批量重写私人输出。若未来用户要求更新特定历史报告，作为明确输出操作记录输入、备份及验收。
- 执行者可以根据代码证据调整具体函数/模块设计，但须在这里说明原因，保持全部验收目标；不能静默删减 S0–S8。

## 结果与复盘

S0–S8 全部完成。Q1–Q8 的修复、长期测试与真实样本核对详见 [验收记录](../../user_guides/weekly_report_reliability_validation.md)。

- 固定 36 篇共享范围判定仅排除两篇负例；隔离冷/热回放保留 34，结果守恒；热回放零来源/模型请求。替身耗时 7.608/9.083 秒仅为管线开销，不宣称真实推理加速。
- 两篇真实摘要的实际面板冷/热任务 88.3/1.6 秒，真实模型请求 3/0、来源请求 8/0；心跳、来源降级、计时和终态可见。计数表头修正后另一次面板热运行仍零请求。
- 两篇真实本地 PDF 全部可用正文覆盖 43,460/38,538 字符，4/12 块全部成功；科学关键事实经原文核对，fixture 4/4 一致。真实服务长探针未复现截断，不能推广为所有后端无风险。
- 461 passed、Golden 3/3、default/UI/output gate、consistency doctor、entropy、harness audit、diff 检查均通过；输出 gate 扫描非空 4 文件，另核对 144 内部链接；日期/latest/数据库一致，模型任务后释放。
- 相关缓存版本升级，旧笔记未知覆盖保持 unknown；复用及摘要升级默认均开启，独立可控；失败升级保留旧笔记。静态默认值/提示要求/UI 片段提取已同步 source of truth，不放宽预算。
- 原 397.6 秒混合耗时缺细事件，无法事后精确归因；新冷运行模型 86.793 秒、来源解析 0.012 秒、写笔记 0.963 秒，嵌套周报综合不可重复累加。固定失败来源不代表真实网络性能。
- 工作区既有改动保留；已有 pending 标签资产及 maintenance_budget 与初始快照一致。没有重写私人 vault，没有删除历史数据，没有提交、推送或发版。
- 逐字证据护栏不替代完整科学语义审核。宽泛历史内容校准与资源优化未被全部关闭，仅更新本轮已完成子项。

## 验证

### 本次计划落盘的文档验证

- 2026-11-18：git diff --check 通过；直接调用项目 run_exec_plan_check / run_docs_review 均 overall=ok、issues=0；计划识别为 9 个待办、0 个完成。
- 2026-11-18：计划引用文件存在性、GovernanceBoard 活跃计划链接及 S0–S8 待办完整性检查通过。
- 上述为计划创建轮的历史记录；实施结果以下文最终验收及独立验收记录为准。

### 实施时命令与环境边界

以下命令在仓库根目录运行。先核对 `config.py` 的运行态与输出路径解析，业务回放/真实模型测试使用隔离的 SCIENCEMONITOR_OUTPUT_ROOT、SCIENCEMONITOR_STATE_ROOT 或对应 DATA/LOG 覆盖；不能只隔离输出却继续写生产数据库。不要把私有路径写入可提交配置。

相关定向测试（按实际修改选择，新增测试文件也必须加入）：

```bash
./.venv/bin/python -m pytest -q tests/test_report_quality_regressions.py tests/test_reporting.py tests/test_llm.py
./.venv/bin/python -m pytest -q tests/test_topics.py tests/test_pipeline.py
./.venv/bin/python -m pytest -q tests/test_full_text_acquisition.py tests/test_article_fetch.py tests/test_article_summaries.py
./.venv/bin/python -m pytest -q tests/test_config.py tests/test_config_ui.py tests/test_token_monitor.py
```

阶段及最终检查：

```bash
git diff --check
./.venv/bin/python -m pytest -q
./scripts/run_science_monitor.sh doctor --consistency-only
./scripts/run_science_monitor.sh golden-eval
./scripts/run_science_monitor.sh entropy-check
./scripts/run_science_monitor.sh harness-audit --no-write-report
./scripts/run_science_monitor.sh harness-check --profile default
./scripts/run_science_monitor.sh harness-check --profile ui
./scripts/run_science_monitor.sh harness-check --profile output
./scripts/run_science_monitor.sh real-eval --check-fixtures
```

- output gate 应指向实际已生成测试笔记的隔离输出，扫描 0 个文件的 empty 不等于输出验收通过。
- 涉及真实案例链路时核对 fixtures；改变输出基线前确认新行为正确，不能用 update-fixtures 自动抹平失败。
- 修改标签规则还须运行相关标签测试；reconcile-output 若必要，只先在隔离副本运行，生产库另需明确任务范围。
- default harness 可能已含全量测试/golden；同一改动且结果已充分覆盖时不必反复重复执行，但保留证据。
- 如进入正式发版，再按 release_checklist 执行维护 auto-repair、完整 release gate 和版本流程；本计划不自动触发发布。

### 最终验收清单

| 项目 | 必须满足的标准 | 证据位置（执行时补） |
| --- | --- | --- |
| Q1 引用 | 两组真实错误拦截；缓存/人工导入不绕过；新结论有证据映射；无裸 Paper N | test_weekly_reliability.py、test_report_evidence.py；隔离最终报告 |
| Q2 范围 | 两个负例排除；JENI/行星磁层/电离层桥接正例保留；新旧入口一致 | test_weekly_reliability.py；fixed_scope_decisions.json、fixed_replay_v6.txt |
| Q3 退避 | 固定 HTTP 回放符合请求数断言；其他服务仍可用；重试遵守服务边界 | test_source_backoff.py、test_full_text_acquisition.py；panel 来源诊断 |
| Q4 统计 | 结果互斥守恒；来源与分析覆盖分开；仅摘要/未知可见 | test_run_events.py、test_weekly_integration.py；panel_final_metrics_before_table.json |
| Q5 UI/ETA | 长等待可观察；旧线程不污染新任务；低样本不伪造估计 | test_run_events.py、test_config_ui.py；ui_clock_red/green、面板18个心跳 |
| Q6 内容 | 套话/重复已知样例消除；期刊成员一致；极区语义区分 | test_report_content_quality.py、test_tag_review.py；Golden及真实原文抽查 |
| Q7 容量 | 实际服务诊断记录；完整区间覆盖；尾部证据测试；块失败恢复；限长不伪报成功 | test_analysis_capacity.py、test_llm.py；ollama_diagnostic.json、real_eval_final.txt |
| Q8 口径 | 窗口文章数与新增入库数明确区分 | test_reporting.py、table_count_red/green；最终表头及唯一论文计数 |
| 保持能力 | 输出保护、全文升级、缓存、链接/数据库/latest 一致、模型生命周期无回退 | panel_integrity_final.json（144链接）、真实面板及集成测试 |
| 工程治理 | 定向/全量测试及适用 gate 通过，文档同步，未放宽预算掩盖问题 | harness_default_accepted.txt、ui_accepted.txt、output_accepted.txt、entropy_accepted.txt |

最终归档验证：2026-11-19，详见验收记录；运行态证据统一位于 tmp/weekly_reliability，长期回归在 tests/ 与 evals/。

归档后复核：exec_plan/docs 均 passed、issues=0；本计划严格结构检查通过，9 项 checked、0 项 pending。既有 pending JSON/Markdown 与维护预算差异逐字匹配初始快照；隔离面板已停止。证据 archive_verification.txt。
