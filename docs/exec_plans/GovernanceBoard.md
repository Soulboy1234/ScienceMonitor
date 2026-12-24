# Governance Board

这个文件是 `ScienceMonitor` 的统一治理总览。

作用只有一个：防止“计划、问题、日志、版本、评测”分散后被遗忘。

## 当前状态

- 当前主线开发版本为 `v3.1.0`，见[周报修订集成记录](completed/2026-12-24_integrate_3_1_0.md)和[版本记录](../../CHANGELOG.md)。
- [自动复读与题名校对](completed/2026-12-24_automatic_brief_reread.md) 已完成。普通周报流程自动查证和订正，保护人工批注。真实面板对 28 篇材料完成升级与重复生成验证。
- [本机科学简报与周报逐篇速览](completed/2026-12-24_scientific_briefs.md) 已完成。正文和摘要按五项取证，缺项自动重查。真实面板生成与复用已验证，科学结论仍以原始论文为准。
- [周报任务控制与手动补齐](completed/2026-12-24_weekly_controls.md) 支持暂停、继续、停止和按原窗口补齐 PDF。每源默认抓取 100 条候选。
- [周报科学复核与综合准入](completed/2026-12-24_weekly_science.md) 已完成程序修复。固定案例状态 2/2 匹配，正文 0/2 匹配，两篇仍需复核。原基准及人工核准要求不变。
- 上一开发基线 `v3.0.0` 的公开备份为 `backup/v3.0.0-20261223`，见[主线备份记录](completed/2026-12-23_main_baseline.md)。
- 变更日志中最近的正式版本为 `v2.2.0`。2026-12-24 核对的 [GitHub Latest Release](https://github.com/Soulboy1234/ScienceMonitor/releases/latest) 为 `v1.3.0`。
- 当前结构治理状态：Phase 1 到 Phase 11 已完成；`chatgpt_web_manual` 工作流已完成并记录为 `v1.1.0`；agent skill、私有路径覆盖和格式审核治理已记录为 `v1.2.0`；`v1.3.0` 已完成大检查、provider 语义收束和根文档契约治理；`v1.4.0` 已完成 UI 重构、标签治理重构、token 监测和输出文件保护治理；`v2.0.0` 已完成 Ollama 本地模型接入、周报输出与推荐链路优化、维护预算重校准、entropy 检查修复和完整 gate 复核；`v2.1.0` 已完成 Ollama 长任务稳定性、深度解读批处理与质量模式、周报摘要兜底、标签治理强化和 config-ui 运行反馈修复；`v2.1.1` 已完成稳定性与安全性验证、分层 harness release gate、资源预检和 config-ui 安全边界收束；`v2.1.2` 已完成深度解读恢复、PDF 抽取、标签治理资产同步和发布 gate 复核；`v2.1.3` 已完成标签生成审计、隐私路径清理、稳定性验证和发布 gate 复核；`v2.2.0` 已完成全文来源、领域准入、证据覆盖、周报质量、运行事件、UI 可读性和配置治理的阶段性收敛
- [周报逐篇打开与自动匹配 PDF](completed/2026-12-23_weekly_manual_pdf.md) 已完成。可在周报页逐篇打开 Wiley 阅读器。已核验的全文进入来源缓存，待处理清单自动更新。
- [Wiley TDM 钥匙串接入](completed/2026-12-23_wiley_keychain.md) 已完成。桌面周报支持本机凭据，单篇无权访问不会停止其他论文的补取。
- [周报全文获取与待复核笔记展示](completed/2026-12-23_weekly_access_review.md) 已完成。[日常 Chrome 与授权 PDF](completed/2026-12-23_regular_chrome.md) 接替旧版专用会话，默认与 UI Harness 通过。
- [macOS 一键安装包](completed/2026-12-04_macos_installer.md) 已完成并归档，形成自动配置 Python、Ollama、模型、启动入口和教程的可验证 DMG 构建链路。[周报中文链接标题](completed/2026-12-03_weekly_chinese_link_titles.md) 已完成并归档，周报论文入口统一使用中文标题且保留推荐区英文原标题。[v2.2.0 发布收敛](completed/2026-12-01_release_v2_2_0.md) 已完成并归档，发布快照和标签按既有两提交流程固定。[周报状态左右分栏](completed/2026-12-01_weekly_status_columns.md) 已完成并归档，三个高密度面板已拆为成功/异常双列，心跳改为本地时间且移除了不可靠的预计耗时。[周报状态后续修订](completed/2026-12-01_weekly_status_followup.md) 已完成并归档，当前期刊来源已前置，来源请求面板同时展示正常访问、失败和冷却跳过。[周报运行状态可读性](completed/2026-12-01_weekly_status_readability.md) 已完成并归档，UI 周报运行指标现按六类显示标题、数值与口径说明，统计语义未改变。[周报真实运行故障与可读性优化](completed/2026-11-20_weekly_run_quality_optimization.md) S0–S5 已完成并归档。[真实论文漏收修订](completed/2026-11-20_real_paper_scope_fix.md) S0–S4 已完成并归档；此前基于合成边界的草案仍为撤回。[二次修订](completed/2026-11-19_scope_and_coverage_bugfix_round2.md)、[前序修订](completed/2026-11-19_weekly_reliability_bugfix_followup.md) 和 [首轮计划](completed/2026-11-18_weekly_report_reliability.md) 的归档及验收历史保留。
- 当前已确认的本轮 correctness 项 R1/R2 均已关闭；真实回放恢复原四篇及额外 Cassini 一篇，其余 434 条决定/成员不变。D1/D2 的合成输入仍不作为本轮修改或发布阻塞依据；L1 暂不列必改。未自动发版，正式发布仍须 release checklist。

## 当前 Gate 状态

- 代码维护 gate：
  - 命令：`./scripts/run_science_monitor.sh maintenance-check --auto-repair --max-passes 2`
  - 最新报告：`log/maintenance/latest.md`
- Harness gate：
  - 命令：`./scripts/run_science_monitor.sh harness-check --profile default`
- 熵检查：
  - 命令：`./scripts/run_science_monitor.sh entropy-check`
- 全量测试：
  - 命令：`./.venv/bin/python -m pytest -q`

注意：

- `latest.md` 只代表最近一次维护运行结果，不等于正式发版状态
- 正式发版时仍需按 `release_checklist.md` 再跑一轮完整 gate

## 当前评测状态

- Golden 基线：
  - 定义：`evals/golden/`
  - 运行产物：`log/golden_eval/`
- 真实案例基线：
  - 案例清单：`evals/real_cases/cases.json`
  - 已认可 fixture：`evals/real_cases/fixtures/`
  - 运行产物：`log/real_case_eval/`

## 当前问题分层

### 发布阻塞项

- v3.1.0 延续上一开发基线的正式发布阻塞项。独立科学复核和真实案例验收仍未完成，保留已认可的基准。

- 这里仅记录“会阻止当前目标版本发布”的问题
- 上轮周报可靠性 Q1–Q8 的归档及验收历史：[归档计划](completed/2026-11-18_weekly_report_reliability.md)、[验收记录](../user_guides/weekly_report_reliability_validation.md)。当时记录 461 passed、Golden 3/3、真实 fixture 4/4 及适用 gate 通过；未自动发版。2026-11-19 独立复核重新确认 461 passed，但额外边界测试发现以下问题，原记录不能作为当前无缺陷结论。
- `已关闭 / High / B1`：证据子串校验允许删除否定或限定后生成反向结论。
- `已关闭 / High / B2`：full 来源下弱词主题可让无领域证据的 uncertain 论文进入分析。
- `已关闭 / High / B3`：含科学结果和多条 DOI 引用的混合正文可被判为纯参考材料，空证据计成功。
- `已关闭 / Medium / B4`：ETA 通用规划键无法匹配实际分桶样本，有样本仍估算中。
- 四项已由 [后续修订计划](completed/2026-11-19_weekly_reliability_bugfix_followup.md) 完成红测、修复、独立自查和最终验收；[修订验收记录](../user_guides/weekly_reliability_bugfix_validation.md)：525 passed、Golden 3/3、UI/非空 output、真实 fixtures 4/4 及适用治理检查通过。早期测试词云输出副作用和隔离修复亦已记录，不以绿测隐去。
- 2026-11-19 再次独立复核：525 passed、51 warnings、29.49s，`git diff --check` 通过，但新边界复现以下问题，现由 [二次修订计划](completed/2026-11-19_scope_and_coverage_bugfix_round2.md) 完成修复与验收；上述关闭状态仅表示原反例已修，不能用于宣告所有边界完成。
- `已关闭 / High / C1`：Results 中作者年份开头、DOI 结尾的科学叙述仍被判 references_only；5887 字符合成多块样例中 5291 字符被跳过，最终仍 complete。
- `已关闭 / High / C2`：强制领域准入遗漏 solar energetic particles、magnetotail 等明确对象，主题分类正确的相关论文仍被 full 来源过滤。
- `已关闭 / Medium / C3`：按 not/without/previous 等词删除整句摘要，否定科学结果被误当作无领域证据。
- 二次修订验收：[验收记录](../user_guides/scope_coverage_round2_validation.md)。最终全量 637 passed、定向 230 passed、Golden 3/3、非空 output 扫描 5 文件、doctor/entropy/audit/default 通过；真实 fixture 经已审响应离线重放与合法热缓存原 CLI 均 4/4，未更新 fixture。额外实际模型冷跑有漂移和非法片段 ID 失败，已单独保留，不能称冷模型通过；全部核心确定性边界与失败保护已验证。
- 2026-11-19 后续复核曾记录 637 passed、55 warnings、39.19s，C1 原例科学覆盖 5887/5887；另以合成边界提出 D1/D2。2026-11-20 按用户要求改用真实案例，撤回该草案的预设重构与合成输入验收要求，不把撤回写成修复完成。
- `撤回本轮修改依据 / D1、D2`：热层/黑洞拼接和中文句均不是实际采集论文；本次 439 条记录无中文标题/摘要。保留历史观察，不以它们要求扩大任务。
- `本次抽样通过 / L1 可用性`：两篇真实来源使用空分析缓存及实际 qwen3.8:27b-mxfp8 分析，共 10 次请求成功，无非法 ID；耗时 50.90/68.32 秒。历史失败不删除，但本轮不强制重构模型选择机制。
- `已关闭 / Medium / R1`：`10.1029/2025JA034871`、`10.1029/2025JA034436`、`10.1029/2025JA034891` 的地球前震区/MMS 研究原始标题摘要充分；修复前 uncertain，现均 include，原 full 来源新抓取及历史业务读取恢复。
- `已关闭 / Medium / R2`：`10.1126/sciadv.adw1162` 研究太阳风与月球负离子/等离子体；修复前因 lunar surface 被 exclude，现 include，原 watchlist 及历史读取恢复。旧快照 include→exclude 的回归记录保留。
- 真实核验范围及证据：[真实论文复核记录](../user_guides/real_case_review_2026_11_20.md)。439 条范围重放中 412 include/16 uncertain/11 exclude；仅确认至少四篇漏收，不把全部 27 条 non-include 视为错误。四篇已在线核对 Crossref 原始标题/摘要，修复已按 [归档计划](completed/2026-11-20_real_paper_scope_fix.md) 执行；基线数字保留为修复前事实。
- 2026-11-20 真实修订验收：[验收记录](../user_guides/real_paper_scope_fix_validation.md)。439 条回放变为 417 include/12 uncertain/10 exclude；新抓取保留 416、历史准入 417。仅五篇恢复（R1 三篇、R2、原摘要明确 plasma sheet 的 Cassini 土星射电论文 `10.1029/2026JA035653`）；四篇真实负例仍过滤，原三篇热层对照保留，隔离新抓取/历史队列/周报统计一致。最终源码全量 648 passed、Golden 3/3、doctor/entropy/audit/default/diff 通过。没有更新生成 fixture、配置、偏好或预算，没有向私人输出库生成笔记；本轮未调用模型，报告业务测试仅验队列/统计，不冒充冷模型生成。
- 更广泛科学语义评测与首轮分块成本优化继续在 Todo/tech_debt_tracker 跟踪，不替代后续正式发布 gate。

### 近期待办

- 2026-11-20 周报运行优化已关闭本期 HTML 污染、选材重复和状态歧义。四篇使用当前模型冷跑恢复，隔离周报显示 34 篇可用总结，分批 24 → 3 次、回退 9 → 0。全量 661 passed、Golden 3/3、默认/UI/非空输出 gate 通过。历史真实案例热缓存 4/4，独立冷跑仍有漂移与分块选择失败。[验收记录](../user_guides/weekly_run_quality_optimization_validation.md)
- 位置：`docs/exec_plans/Todo.md`
- 适用：已经明确、但暂不立项的短中期事项

### 长期工程债

- 位置：`docs/exec_plans/tech_debt_tracker.md`
- 适用：结构性问题、长期方向、非当前版本阻塞项

### 已完成治理记录

- 位置：`docs/exec_plans/completed/`
- 适用：已经做完的阶段计划、关键决策与迁移记录

## 记录边界

### 计划记在哪里

- 正在做的复杂事项：`docs/exec_plans/active/`
- 完成后的计划：`docs/exec_plans/completed/`

### 问题记在哪里

- 会阻止当前目标版本发布的问题：本文件 `发布阻塞项`
- 已排队、近期想做但未开工的问题：`Todo.md`
- 长期工程债：`tech_debt_tracker.md`

### 日志记在哪里

- 维护循环报告：`log/maintenance/`
- Golden eval 运行结果：`log/golden_eval/`
- 真实案例运行结果：`log/real_case_eval/`
- LLM 临时工件：`log/llm_tmp/`

### 版本与发版记在哪里

- 版本历史：`CHANGELOG.md`
- 发版流程：`docs/user_guides/release_checklist.md`

## 更新规则

出现以下情况时，必须更新这个文件：

- 当前目标版本发生变化
- 发布阻塞项新增、关闭或优先级变化
- `active/` 从空变非空，或从非空变空
- 评测治理策略发生变化
- 维护 gate 的标准发生变化

出现以下情况时，不需要更新这个文件：

- 单次 maintenance 运行成功
- 单次 golden/real eval 运行成功
- 普通代码修改但未改变治理状态

## 推荐使用顺序

1. 先看本文件，确认当前项目所处状态
2. 再看 `AGENTS.md`
3. 如果有进行中的计划，再看 `docs/exec_plans/active/`
4. 如果要发版，再看 `docs/user_guides/release_checklist.md`
