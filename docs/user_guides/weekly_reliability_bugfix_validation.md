# 周报可靠性后续修订验收（2026-11-19）

本记录补充修正上一轮验收结论。上一轮 461 项测试全部通过，但没有覆盖 B1–B4；原验收历史保留在 weekly_report_reliability_validation.md。本轮以开始时的未提交工作树为基线，快照位于 `tmp/weekly_bugfix/baseline_hashes.json`、`initial.patch`，没有以 HEAD 覆盖历史改动。

## 根因与修复

| 项目 | 修复及消费入口 | 长期回归 |
| --- | --- | --- |
| B1 | 完整 one_sentence/body 为取证单元；优先只选 ID、text 留空由代码取回；非空 text 必须完整等值，每条引用都支持。自动、分批、缓存、人工和直接 Markdown 共用校验；旧人工上下文须重建 | test_weekly_bugfix_followup、test_report_evidence、test_weekly_reliability、test_reporting、test_llm |
| B2 | scope-v3-domain-required 要求领域证据；full 不免除准入。uncertain 标明 awaiting_abstract 或 no_domain_evidence_in_available_material，补摘要可恢复；抓取、历史队列、missing-source 使用同一判定，保留数据库和旧笔记，手动 AI 深读不变 | test_weekly_bugfix_followup、test_topics、test_pipeline、test_report_quality_regressions |
| B3 | 先保留章节边界，引用密度不能证明整块为参考材料；作者/年份/末尾 DOI 结构覆盖全部材料才允许空证据。科学/未知空证据有界修复失败即 incomplete；块缓存校验完整 ID/quote，覆盖区分科学、参考、失败和未知 | test_weekly_bugfix_followup、test_analysis_capacity、test_article_fetch、test_article_summaries、test_llm |
| B4 | 同 provider/model 的真实分桶历史驱动 ETA；未知规模用样本范围。逐论文预留在复用/失败/跳过后结清，缓存和升级关闭/冷却减少工作；分块调整计划，重试不消耗后续预留，父周报操作不重复计子调用，UI 新任务及终态清 ETA | test_weekly_bugfix_followup、test_run_events、test_weekly_integration、test_config_ui、test_pipeline |

新测试均标为合成边界，使用临时根目录、模型/HTTP 替身或固定时钟，不冒充真实观测。R0 原有基线为 **461 passed / 47 warnings / 35.20s**；B1–B4 四项新增业务断言在未修复代码上均失败，见 `red_tests.txt`。

## 独立自查与关闭记录

| 对象 / 新输入 | 预期与实际 | 结论 / 证据 |
| --- | --- | --- |
| B1：跨行“仅在南半球观测窗口”后接结果；英文 notable / not able；分号和小数及额外错误引用 | 完整父字段和每条引用均保留边界；最初发现本地 fallback 按换行丢条件，红测后改为完整父字段 | finding 关闭；r5_red / r5_green、test_r5_b1_fallback_keeps_cross_line_parent_limit。原内容回归改为严格检查完整父字段，仍要求包含具体科学结果、排除套话 |
| B2：不同标题的 operational / prediction / 裸 scintillation，在 full/topic_filter/watchlist 和历史读取 | 均不进入自动模型队列；历史仍存在。缺摘要补得 satellite drag 可恢复，补得矿物学摘要仍待定；JENI、行星磁层、GNSS、卫星阻力、地球电离层桥接保留 | 无未关闭 finding；B2 参数化测试及隔离回放 |
| B3：无标准标题科学句带 DOI；“We compare…”；null、非标量字段、旧 reference_only 块 | 最初作者格式规则误接收科学句，随后补作者前缀语法；列表型 category/fragment_id 最初触发 TypeError，补类型检查后只有有界失败。旧错误块重做，其他合法块复用 | finding 关闭；r3_boundaries / r5_red / r6_targeted，块缓存恢复测试 |
| B4：先失败、重试再换论文；未知 bucket；不同模型；daily 嵌套；UI 旧 ETA | 最初重试会消耗未来预留，补非预留重试和操作归属；同类实际落盘重载样本产生范围，不同模型/指定未见 bucket 为 unknown，终态无假待办 | finding 关闭；r5_red / r5_verified、daily_nested、真实事件测试 |
| 交叉：B2→B4，B3→旧笔记/B4，B1→最终报告/热缓存 | 2 条历史记录仅 1 条准入；失败分析不覆盖旧笔记；恢复 complete；错误正向 claim 无法进入最终报告，热跑不请求来源/模型 | replay.txt / replay_project_v3/metrics.json，R6 隔离回放 |
| 真实 PDF 清洗 | 漠河 PDF 并排后记标题丢失导致参考块变 unknown 并被正确拦截；保留并排标题后科学正文可完整分析。References 后另有科学章节时不截掉后续科学结果 | finding 关闭；pdf_sections_red、test_r6_pdf_side_by_side_backmatter_heading_preserved_before_cleanup |

审查沿输入→范围→来源→块缓存/上层缓存→最终 Markdown→失败恢复逐层阅读本轮差异，比较 R0 快照而非机械审核 HEAD。`current_source.diff` 是中途快照；最终差异清单在 final_review.json。完整字段摘录与来源块可追溯性不等于证明所有科学推理，实际模型内容仍需原文复核。

## 实际验证边界

业务回放隔离 DATA/LOG/OUTPUT，配置副本不含 local.paths.json，UI 状态属于隔离项目。没有改写私人报告、笔记或生产论文数据库。早期既有测试/Golden 按本机路径重绘了私人输出中三张测试日期词云（2026-03-14、04-06、04-27），已如实记录此副作用；无任务前图片快照，不宣称已证明内容与原图相同。随后在 pytest 中隔离仓库根目录输出，Golden 自带临时输出，并加输出哨兵测试；最后一轮检查后图片时间戳未再改变。pytest 和临时输出曾影响 pending JSON 计数/Markdown，二者最终均逐字恢复为 R0 快照。维护预算逐字保持 R0 原值，不清全库缓存。

确定性回放使用真实管线和受控来源/模型；源数据明确为合成边界。检查日期报告、latest、数据库、笔记、缓存二次运行、失败保留和恢复，不能把替身耗时当真实模型性能。

本机实际 Ollama 使用现有 qwen3.8:27b-mxfp8。首次直接 Python 启动未将项目 PDF 工具放入 PATH，摘要降级导致 fixture 失败，此结果未被接受。修正 PATH 后运行实际本地 PDF；漠河不规则后记触发 incomplete 后补上述边界修复。实际取证探针初次使用空摘要种子且关闭补取，得到空候选列表；诊断后改用真实来源摘要恢复既有笔记，不把空候选响应算作有效结论。

首轮重新生成的漠河模型文本把长期地磁极漂移的 184 km、45%→92% 归为磁暴期间瞬时变化；该响应保存在 mohe_rejected_scientific_payload.json，不自动更新基线。实际服务按原文复核反馈重新生成，修订结果及核对证据记录在 real_contract_validation.json。此为样本科学内容的人工复核反馈，不声称已由本地可追溯性校验解决全部科学语义错误。

缓存：report-evidence-v3-complete-selection / report_v12；capacity-v4-section-coverage，全文 article_v9 / deep_read_v9。短摘要缓存不全量失效；旧短摘要键下的 v3 chunked payload 仍须拒绝，旧人工上下文不能绕过。

## 最终结果

- 最终 default gate：overall=ok，**525 passed / 51 warnings / 27.13s**，Golden **3/3**；UI gate：overall=ok，39 项功能测试及视觉检查通过。warnings 为既有弃用提示，新增加的次数来自新增渲染用例。
- 非空 output gate：overall=ok，扫描 3 个业务 Markdown 文件（总结、日期报告、latest），标签治理及内容标签审核均通过。另检查 61 个 Markdown 中 117 处内部链接，无缺失；日期报告/latest/数据库正文一致。
- 真实 Ollama：完整合法结论 1 条并生成可用引用链接；真实正文加参考条目样本产生 6 条有效证据。ResNet 完整可用科学正文 43,460 字符、5 块；漠河 23,887 字符、3 块，全部覆盖，失败/未知区间为零。后者长度变化源于恢复明确后记标题后清理参考文献及侧栏，不是模型前字符限长。
- 首轮漠河错误因果归因未更新基线；复核反馈后由实际模型重生成，保留观测 410/505 m/s、长期漂移 1981–2025 的 184 km 和 45%→92%、摩擦加热定量限制。ResNet 核对 CHAMP 训练、GRACE-A 泛化检验、400 km 归一化、35 层及 AE/SYM-H 作用。仅据此更新两篇 summary fixture，status 和 Golden 未更新；最终真实 fixture **4/4**，更新后再次运行匹配。
- 冷热隔离回放：2 条历史记录、1 条业务准入；热跑 **0 来源/模型请求**；科学块空证据失败不覆盖旧笔记，恢复 complete。冷调用为替身及多章节边界，不能解释为真实性能开销。实际模型在任务后已释放。
- consistency doctor、entropy、harness-audit --no-write-report、git diff --check 通过。总代码行数 26,630 / 26,637，未放宽预算；工作区原有源码/配置和标签资产保留，无提交、推送、发版或私人笔记迁移。
- 所有本轮核心 finding 已关闭。已发现的校验工具输出隔离缺口也补代码和回归，早期图片副作用保留记录，不以事后绿测隐去。

本机证据目录 `tmp/weekly_bugfix/`：default_accepted.txt、ui_accepted.txt、output_accepted.txt、real_eval_final.txt、real_contract_validation.json、fixture_approval.json、replay_final.txt、final_integrity.json、final_review.json、final_source.diff。运行态材料不是可移植测试依赖；长期测试位于 tests/test_weekly_bugfix_followup.py（64 项）及相关原有模块。

首次 gate 使用 STATE_ROOT 环境继承到旧测试，造成路径断言失败；最终改为独立 DATA_ROOT/LOG_ROOT（test_runner 会剥离这两个覆盖）并通过，未改测试期望掩盖路径错误。UI 工具产生的附加模拟深读输出单独保留；最终 output gate 使用全新业务回放目录，避免将 UI 测试夹具误当业务输出。

执行计划已完成并移至 docs/exec_plans/completed/2026-11-19_weekly_reliability_bugfix_followup.md；GovernanceBoard 关闭 B1–B4，未触发发版。最终 CLI 输出 gate 也会重算 pending 资产，因此所有 CLI 完成后再次逐字恢复 R0 JSON/Markdown。
