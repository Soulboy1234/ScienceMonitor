# Source of Truth Matrix

## 目的

这份文档专门回答一个问题：

`ScienceMonitor` 里不同类型的规则，到底应该先改哪里，最终又以哪里为准。

它的作用不是重复 `AGENTS.md` 或 `ARCHITECTURE.md`，而是把“控制面”拆成可执行的修改规范，避免出现：

- 模板改了，但程序没变
- 提示词改了，但输出结构仍被 Python 固定
- 规则文档写了一套，测试和代码执行的是另一套

## 总原则

先判断你要改的是哪一类问题：

1. 研究偏好和优先级
2. 输出结构和渲染格式
3. LLM 提示词和分析口径
4. 标签归一化和主题分类
5. 测试护栏和验收标准

然后再按下面的矩阵处理。

## 当前矩阵

| 控制面 | 当前主要 source of truth | 参考/辅助文件 | 说明 |
| --- | --- | --- | --- |
| 运行路径、运行开关、LLM 提供方 | `PROJECT_CONFIG.md` + `config/*.json` + `src/sciencemonitor/config.py`；缺字段/首次初始化以 `config/defaults/*.json` 为缺省值 | `README.md` | 真正运行时以配置文件和 `config.py` 解析结果为准 |
| macOS 安装介质与首次模型配置 | `scripts/build_macos_installer.sh` + `scripts/installer/macos/` | `docs/user_guides/macos_installer_quick_start.md`、`README.md` | 构建参数只决定安装时的初始模型；安装副本落地后仍以 `PROJECT_CONFIG.md` 与 `config/analysis.json` 为运行时 source of truth |
| 用户研究偏好、重点提醒 | `config/research_preferences.json` | `PROJECT_CONFIG.md`、`reporting.py`、`llm.py` | 运行时以这份 JSON 为准；日常编辑入口在 `PROJECT_CONFIG.md` 的研究偏好同步段 |
| 期刊监控范围 | `config/sources.json` | `README.md`、用户说明 | 监测什么期刊最终以 `sources.json` 为准 |
| 主题分类与保留逻辑 | `config/topics.json` + `src/sciencemonitor/topics.py`（含监测范围排除） | `docs/workflow_specs/rules.md` | 主题和相关性判断是“配置 + 代码”共同决定，说明文档只是原则层 |
| 标签归一化与同义词映射 | 正式 tag：`config/tag/formal_tags.md`；机器规则与运行词表：`config/focus_tags.json`；预选 tag：`config/tag/pending_tags.md` + `config/pending_tags.json`；执行层：`src/sciencemonitor/tags.py` + `src/sciencemonitor/tag_review.py` + `src/sciencemonitor/tag_governance.py` | `docs/workflow_specs/literature_note_style_guide.md`、`docs/workflow_specs/hierarchical_tag_reference.md` | 正式 canonical tag 的人工 source of truth 是 `formal_tags.md`；机器规则仍保留在 `focus_tags.json`；运行时新增 tag 会先经过标签审核层，尽量归并 formal；无法覆盖时才进入 pending |
| 代码熵预算 | `config/maintenance_budget.json` + `src/sciencemonitor/entropy.py` | `docs/user_guides/maintenance_governance_runbook.md`、`docs/exec_plans/tech_debt_tracker.md` | 代码体量、超长函数和 import cycle 的预算以 `maintenance_budget.json` 为准；runbook 只解释如何使用 |
| 全文获取、身份校验、缓存与失败重试 | `article_fetch.py` + `full_text_acquisition.py` + `full_text_discovery.py` + `article_source_cache.py` | `README.md`、`full_text_cli.py` | 不以下载成功代替全文验证；公开版本保留来源 URL；摘要笔记仅在后续生成任务中升级 |
| 单篇总结最终 Markdown 展示结构 | `config/templates/article_summary_template.md` + `src/sciencemonitor/article_summaries.py` 的模板渲染器 | `docs/workflow_specs/article_summary_template_guide.md`、`docs/workflow_specs/literature_note_style_guide.md` | 模板现在控制区块顺序和展示版式；代码继续提供字段内容、兼容修复和校验契约 |
| 周报 PDF 补取 | `pipeline.py`、`weekly_chrome.py`、`weekly_downloads.py`、`weekly_pdf_inbox.py`、`publisher_browser.py`、`wiley_tdm.py`、`source_quality.py` | `config/sources.json`、`ui_assets/chrome_helper/`、`README.md` | 匹配本地文件，按授权使用日常 Chrome 或 Wiley TDM。用户逐篇打开订阅阅读器。面板根据原任务和已验证来源缓存更新待补清单，保留历史统计、限流与摘要回退。新增期刊需同步发布域、助手权限和入口测试。 |
| Wiley TDM 凭据 | `wiley_tdm.py` | `scripts/configure_wiley_tdm.command`、`README.md` | 显式环境变量优先，空值禁用。未设置时仅 macOS 查询钥匙串。面板只显示配置状态，令牌不进入仓库配置与报告。 |
| 周报任务控制 | `weekly_controls.py`、`config_ui_report_jobs.py`、`run_events.py` | `config_ui.py`、`config_ui_runtime.py`、`render_weekly_report_view.html`、`config_ui.js` | 按运行号控制，保持互斥。写入周报前确定是否停止。 |
| 周报手动全文 | `weekly_pdf_actions.py`、`weekly_pdf_inbox.py`、`weekly_downloads.py` | `weekly_chrome.py`、`source_quality.py`、`article_source_cache.py`、`render_weekly_pdf_actions.html` | 文件名仅初筛，正文与身份校验成功才缓存。明确提交后重建，保留综合准入要求。 |
| 原流程终稿复核与综合准入 | `claim_review.py`、`science_review.py`、`summary_coverage.py` | `llm.py`、`article_results.py`、`analysis_capacity.py` | 单篇候选逐批复核，受影响的终稿重新举证。清单、模型、引文、终稿和覆盖共同决定自动准入。 |
| 周报栏目证据及重选 | `report_evidence.py`、`report_batches.py`、`reporting_support.py` | `llm.py`、`llm_api_support.py`、`llm_contracts.py` | 严格限定片段、成员及栏目。批次、成员和引文中的回退均影响缓存复用。 |
| 周报笔记分组与诊断 | `summary_coverage.py`、`report_review_notes.py`、`weekly_diagnostics.py`、`run_events.py` | `config_ui_result_cards.py`、`ui_assets/config_ui.js` | 待复核保留链接、理由和词云资格。分析结论仅使用可用组。来源请求次数、受影响的论文数、下载和实际分析分别统计。 |
| 周报最终 Markdown 展示结构 | `config/templates/daily_report_template.md` + `src/sciencemonitor/reporting.py` 的模板渲染器 | `docs/workflow_specs/daily_report_template_guide.md`、`docs/workflow_specs/literature_note_style_guide.md` | 模板控制“周报信息 / 今日概览 / 文章推荐 / 主题推荐 / 各期刊主题汇总 / 其他”的正式结构；代码负责统计、主题聚类和块级内容生成 |
| 深度解读最终 Markdown 展示结构 | `config/templates/deep_reading_report_template.md` + `src/sciencemonitor/deep_reads.py` 的模板渲染器 | `docs/workflow_specs/deep_reading_template_guide.md`、`docs/workflow_specs/literature_note_style_guide.md` | 模板现在控制正式区块顺序和展示版式；代码继续负责 schema、字段归一化和输出校验 |
| 常规 LLM 单篇总结提示词 | `llm_contracts.py::build_article_prompt` + `config/templates/article_prompt_requirements.md` | `docs/workflow_specs/llm_prompt_contracts.md`、`docs/workflow_specs/article_summary_template_guide.md`、`docs/workflow_specs/literature_note_style_guide.md` | 单篇总结 prompt 当前并不直接读取运行时模板 |
| LLM 周报提示词 | `llm_contracts.py` + `report_evidence.py` + `reporting_support.py` + `config/templates/report_prompt_requirements.md` | `docs/workflow_specs/llm_prompt_contracts.md`、`docs/workflow_specs/daily_report_template_guide.md`、`config/research_preferences.json` | 展示结构由模板控制，但提示词和研究偏好仍由代码与运行上下文主导 |
| 周报 Markdown 合法性检查 | `src/sciencemonitor/reporting_template.py` + `src/sciencemonitor/reporting.py` | `config/templates/daily_report_template.md`、`docs/workflow_specs/report_review_rules.md` | 必需标题、表格结构、固定说明和未替换占位符由 review loop 与代码共同校验 |
| LLM 深度解读提示词与字段 schema | `llm_contracts.py` + `config/templates/build_*prompt*.md` + `deep_read_prompt_requirements.md`；schema 仍由 Python 生成 | `docs/workflow_specs/llm_prompt_contracts.md`、`docs/workflow_specs/deep_reading_template_guide.md`、`config/research_preferences.json` | 这是当前深度解读最核心的控制面之一 |
| 深度解读 Markdown 合法性检查 | `src/sciencemonitor/deep_reads.py` | `config/templates/deep_reading_report_template.md` | 必需标题、禁用旧区块、文本收口当前都由代码校验 |
| 报告生成后格式审核规则 | `src/sciencemonitor/article_summaries.py` + `src/sciencemonitor/deep_read_markdown.py` + `src/sciencemonitor/reporting_template.py` | `docs/workflow_specs/report_review_rules.md`、`config/templates/*.md`、相关测试 | 模板表达静态骨架；编号换行、否定转折清理、摘要级来源说明、eval 链接语义等动态规则由 Python 审核层强制执行 |
| 输出索引和目录挂接 | `src/sciencemonitor/article_index.py` | `docs/workflow_specs/rules.md`、`docs/user_guides/literature_directory_integration_guide.md` | 目录整合原则写在文档里，具体挂接逻辑在代码里 |
| 运行与评测 gate | `src/sciencemonitor/harness.py` + `src/sciencemonitor/doctor.py` + `src/sciencemonitor/golden_eval.py` + `src/sciencemonitor/real_case_eval.py` + `src/sciencemonitor/resource_checks.py` + `src/sciencemonitor/test_runner.py` | `docs/user_guides/eval_governance_runbook.md` | 运行一致性、profile 分层、资源预检、pytest 调用与评测治理以这些 Python 入口为准 |
| 代码维护 gate | `src/sciencemonitor/maintenance.py` + `src/sciencemonitor/entropy.py` + `src/sciencemonitor/resource_checks.py` + `tests/` | `docs/user_guides/maintenance_governance_runbook.md` | 代码级“审核 -> 资源/熵预检 -> 测试 -> 再审核”以维护循环和测试结果为准 |

## 修改时的操作规范

### 1. 改研究偏好

优先修改：

- `config/research_preferences.json`

然后核对：

- `src/sciencemonitor/config.py` 是否仍能正确提取对应章节
- `src/sciencemonitor/llm.py` 和 `src/sciencemonitor/reporting.py` 的偏好使用方式是否还匹配

### 2. 改单篇总结、周报、深度解读的“正式结构”

先区分是哪一种：

#### 2A. 改单篇总结的展示结构

优先修改：

- `config/templates/article_summary_template.md`

然后同步核对：

- `docs/workflow_specs/article_summary_template_guide.md`
- `src/sciencemonitor/article_summaries.py`
- 相关测试

原因：

- 单篇总结现在已经接入模板渲染
- 区块顺序和最终版式优先以模板为准
- 但如果改动触及区块名、占位符契约或兼容逻辑，仍要同步修改代码

#### 2B. 改周报的展示结构

优先修改：

- `config/templates/daily_report_template.md`

然后同步：

- `docs/workflow_specs/daily_report_template_guide.md`
- `src/sciencemonitor/reporting.py`
- 相关测试

原因：

- 周报现在已经进入模板直渲染
- 区块顺序和最终版式优先以模板为准
- 但如果改动触及区块名、占位符契约或统计块生成方式，仍要同步修改代码

#### 2C. 改深度解读的正式结构

优先修改：

- `config/templates/deep_reading_report_template.md`
- 深度解读字段契约与校验：
  - `src/sciencemonitor/deep_reads.py`
  - `src/sciencemonitor/llm.py`

然后同步：

- `docs/workflow_specs/deep_reading_template_guide.md`
- 相关测试

原因：

- 深度解读已经进入模板直渲染，但 schema、字段和校验仍在代码里

### 3. 改写作风格、标签习惯、Obsidian 适配原则

优先修改：

- `docs/workflow_specs/literature_note_style_guide.md`
- `docs/workflow_specs/rules.md`

如果改的是生成后格式审核、自动修复或失败条件，再同步修改：

- `docs/workflow_specs/report_review_rules.md`

如果这会影响真实输出，再继续修改：

- `src/sciencemonitor/article_summaries.py`
- `src/sciencemonitor/deep_reads.py`
- `src/sciencemonitor/llm.py`
- `tests/`

### 4. 改主题分类和标签归一化

优先修改：

- 主题分类：`config/topics.json`
- 正式 canonical tag 集合：`config/tag/formal_tags.md`
- 预选 tag 审阅与转正：`config/tag/pending_tags.md`
- 机器规则、别名、patterns、suppression：`config/focus_tags.json`

必要时再修改：

- `src/sciencemonitor/topics.py`
- `src/sciencemonitor/article_summaries.py`
- `src/sciencemonitor/llm.py`
- `src/sciencemonitor/tag_governance.py`

### 5. 改提示词但不想改最终 Markdown 结构

优先修改：

- `src/sciencemonitor/llm.py`

同时确认：

- 生成结果是否仍能通过 `article_summaries.py` / `deep_reads.py` 的后处理和校验
- 是否需要补测试样例

## 当前最重要的现实判断

### 单篇总结

当前状态：

- 最终 Markdown 版式由 `config/templates/article_summary_template.md` 控制
- `render_article_summary()` 负责把生成好的字段填进模板
- 标签、正文、补充信息等字段内容仍由代码和分析结果决定

所以当前应认定为：

- 模板是展示层主 source of truth
- 代码是字段内容、兼容性和校验契约的主 source of truth

### 周报

当前状态：

- 最终 Markdown 版式由 `config/templates/daily_report_template.md` 控制
- `build_report()` 负责把统计结果、建议块、主题块和期刊块填进模板
- 高亮选择、主题统计和用户偏好加权仍由代码负责

所以当前应认定为：

- 模板是展示层主 source of truth
- `reporting.py` 是筛选逻辑、统计、块级内容和校验契约的主 source of truth

### 深度解读

当前状态：

- 提示词和 schema 决定 LLM 返回字段
- `config/templates/deep_reading_report_template.md` 决定最终 Markdown 结构
- `_render_deep_read_markdown()` 负责把字段填进模板
- `_validate_deep_read_markdown()` 决定什么输出算合法

所以当前应认定为：

- 模板是展示层主 source of truth
- `llm.py` + `deep_reads.py` 是字段契约、归一化和校验的主 source of truth

## 后续治理方向

第二阶段先做到“说清楚谁说了算”。

后续如果继续推进，可以选择两条路中的一条：

1. 保持“代码主控”
   - 文档主要表达规范
   - Python 负责真实渲染
   - 优点是稳定、直接
   - 代价是模板容易漂移

2. 逐步转向“模板/配置主控”
   - 让更多结构从模板或 schema 驱动
   - 代码更多只做填充和校验
   - 优点是规则更集中
   - 代价是迁移成本更高，需要更强测试护栏

当前项目已经进入折中状态：

- 单篇总结、周报和深度解读都采用“模板主控展示层 + 代码主控契约与校验”

所以下一步更适合按模块逐个推进，而不是一次性把所有输出都改成模板直渲染。

## 使用规则

- 只要改动涉及模板、提示词、规则文档、输出结构中的任意两个以上面向，就先回看这份矩阵
- 如果某项 `source of truth` 发生了变化，必须同步更新：
  - `AGENTS.md`
  - `ARCHITECTURE.md`
  - 本文档
  - 对应 ExecPlan

批任务模型生命周期由 `ollama_runtime.py` 与 `pipeline.py` 控制，参数仍以 PROJECT_CONFIG.md / config/analysis.json 为准；成功请求的耗时由 `llm_api_support.py` 提取并由 `token_monitor.py` 写入 API usage 日志。

全文输入策略由 `article_summaries.py::apply_summary_source_material`、`llm.py` 与 `llm_contracts.py::build_article_prompt` 共同执行：完整正文独立传递，只有 `codex_local` 在单篇提示词中使用压缩证据包与字符上限；Ollama 深读及格式重试保留完整可用正文。模型上下文窗口和输出上限仍以分析配置为准，周报继续基于单篇总结归纳。


## 周报可靠性控制面（2026-11-19）

- `monitor_scope.py` 是新抓取、历史业务读取共同使用的 include/exclude/uncertain 决策核心；`topics.py` 继续负责细分主题与来源模式策略。手动深读保持独立。
- `report_references.py` 校验旧 payload 的显式编号，`report_evidence.py` 分配稳定论文/片段 ID、校验逐条证据并生成作者链接；新契约采用原片段摘录，期刊允许集合独立校验。`report_batches.py` 在单次容量不足时按允许集合分批。合法 ID 不等于论文事实全部正确。
- `run_events.py` 与 `config_ui_report_jobs.py` 共同提供事件、互斥结果、来源/覆盖分离、任务心跳和按实际操作样本的剩余时间范围。低样本或未知工作量保留“估算中”。
- `source_backoff.py` / `http.py` 管理任务内服务退避；`full_text_acquisition.py` 保留论文级冷却和获取预算；`summary_execution` 两个配置分别控制复用及复用时升级。
- `analysis_capacity.py` 为自动 provider 生成输入覆盖清单和可恢复块缓存；模型只选择代码分配的片段，原文引句由代码取回。`model_diagnostics.py` 保留失败 usage、终止原因和容量估计方法。UTF-8 字节估计不是精确 tokenizer。
- `summary_coverage.py` 的版本化注释保存来源/分析覆盖及绑定正文哈希的一句话和推荐字段；回链和重载必须保留。旧笔记无这些信息时为 unknown。`report_quality.py` 选择已有具体结论；`report_tags.py` 让周报标签审查使用当前条目对应的笔记。
- `config/templates/project_config_template.md` 只控制配置面板 Markdown 的说明结构；`PROJECT_CONFIG.md` 仍是用户的日常配置入口。静态 prompt prose 在模板资产，Python 仍控制动态输入、schema、来源边界和验证；普通报告展示模板职责不变。

侧栏、总览、运行检查和周报、深读、人工中转、模型、路径与标签设置的静态布局在 `config/templates/render_*.html`，`prompt_assets.render_inline_asset` 负责展开；Python 仍提供已转义的字段和动作。

2026-11-19 复核修订：范围准入以 `monitor_scope.py` 的 include 为条件；uncertain 分为 awaiting_abstract 与 no_domain_evidence_in_available_material，均不进入自动分析，更新时可补摘要复判。full 不构成领域证据，历史读取沿用相同判定并保留数据。`report_evidence.py` 持有完整字段证据契约和自动/人工共用校验，`report_quality.py` 的回退也保留完整父字段。`source_sections.py` 是容量模块的保守区段/引用结构识别器；`analysis_capacity.py` 负责科学/参考/失败覆盖及选择性缓存兼容。`summary_work.py` 仅基于本地笔记、开关、来源缓存、冷却和分析缓存规划操作，`run_events.py` 结清逐论文预留并聚合同 provider/model 的实际分桶样本，父操作含子调用耗时只计一次。

领域与覆盖二次修订：`monitor_scope.py` 是领域对象/关系证据的唯一代码入口；`topics.py` 使用同一准入决策作为锚点，主题映射仍以 `config/topics.json` 为准。`source_sections.py` 在完整区段证明参考属性，身份连同偏移、哈希、规则版本与原因传给分块/缓存/完成校验，科学章节不可降级。`analysis_capacity.py` 的 capacity-v5 拒绝旧 chunked 上层成功并重验可复用块；`summary_coverage.py` 复核笔记关联 manifest，失败回退保留旧文件且不夸大覆盖。验收见 `docs/user_guides/scope_coverage_round2_validation.md`。

2026-11-20 真实范围修订：`monitor_scope.py` 的 `scope-v5-real-space-objects` 增补地球前震区、等离子体片、月球等离子体，并要求 MMS/Cluster 与物理区域/波模在同分句提供证据；`lunar surface` 位置词不单独排除，月壤风化/矿物和撞击坑仍按非空间研究对象过滤。来源模式、主题映射与研究偏好不变。真实输入及旧判定冻结在 `tests/fixtures/real_monitor_scope_cases.json`，由 `tests/test_real_monitor_scope.py` 回放新抓取、历史与周报队列。

2026-11-20 周报运行修订：`html_extract.py` 管理网页主体抽取、结构和正文质量；`article_source_cache.py` 按抽取版本复验 HTML 来源，PDF 缓存沿用原契约。`report_batches.py` 对容量分组各选择一次证据并按成员复用；`report_evidence.py` 执行栏目预算并保留完整证据；`reporting.py` 负责栏目职责、跨栏回指与完整期刊索引。运行反馈分别记录材料来源、分析覆盖、论文结果和周报证据回退。

## v3.1.0 本机单篇总结

| 对象 | 权威入口 | 边界 |
|---|---|---|
| 五项简报配置 | `PROJECT_CONFIG.md` 的 `config/analysis.json` 同步段、`llm.py` | 在 `local_ollama_only` 和 `article_summaries.grounded_brief` 均为真时使用本机简报 |
| 五项简报取证与复用 | `scientific_brief.py`、`brief_reread.py`、`brief_scope.py`、`brief_title.py`、`analysis_capacity.py`、`summary_coverage.py` | 逐篇复读、题名校对、分项补查与原句验证。来源、模型、成稿和校对记录须一致。保留旧文件名时从已核验记录恢复译名 |
| 五项简报提示 | `config/templates/scientific_brief.md`、`scientific_brief_check.md`、`scientific_brief_lookup.md`、`scientific_brief_reread.md`、`scientific_brief_focus.md`、`scientific_brief_qualify.md`、`scientific_brief_title.md` | 写作、判读、缺项检索、全文复读、针对性订正与题名校对。结构、校验和重试由 Python 控制 |
| 失败回退与展示 | `summary_sources.py`、`article_summaries.py`、`article_summary_markdown.py`、`reporting.py`、`report_evidence.py` | 新笔记可在全文处理未完成时单独分析原始摘要。正文五项同段保存，周报按项分行，综合只选独立的完整结果 |
| 原本机流程与缓存 | `src/sciencemonitor/article_results.py`、`llm.py` | V10 选择、导语与写作顺序、完整性、缓存签名、终稿及证据坐标 |
| 数字与取证 | `result_numbers.py`、`result_evidence.py`、`fact_inventory.py` | 量值、单位、原句位置、条件和定向改写的保留条件 |
| 单篇提示 | `config/templates/article_result_lead.md`、`numeric_draft.md`、`numeric_rewrite.md`、`evidence_check.md` | 静态说明与判定类别。`article_results.py` 组织动态字段，`llm_api_support.py` 负责结构化请求 |
| 本机分析限制 | `PROJECT_CONFIG.md` 的 `config/analysis.json` 同步块、`local_ollama.py`、`ollama_runtime.py` | `local_ollama_only` 开启后，保存配置和运行分析均检查 provider 及回环地址，发出内容前核验已安装模型 |
