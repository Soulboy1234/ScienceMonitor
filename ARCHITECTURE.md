# Architecture

## 1. 系统目标

`ScienceMonitor` 把“抓取空间物理论文 -> 过滤分类 -> 生成总结/周报/深读 -> 同步 Obsidian 输出索引”串成一个本地可运行的流水线。

## 2. 主数据流

1. `cli.py` 解析命令
2. `pipeline.py` 调度主流程
3. `crossref.py` + `http.py` 抓取近期论文
4. `topics.py` 做规则分类和相关性过滤
5. `storage.py` 写入 SQLite
6. `article_summaries.py` 生成单篇总结
7. `reporting.py` 生成周报
8. `deep_reads.py` 在用户点名需要时生成深度解读
9. `article_index.py` 修复链接并维护输出侧索引

## 3. 主要子系统

### 3.1 配置层

- `PROJECT_CONFIG.md`
- `config/runtime.json`
- `config/analysis.json`
- `config/paths.json`
- `config/sources.json`
- `config/topics.json`
- `config/focus_tags.json`
- `config/templates/`

`config.py` 负责把这些配置解析为运行时路径和行为开关。

### 3.2 文档控制层

- `config/research_preferences.json`
  放运行时会影响程序判断的研究偏好，当前内容会被代码直接读取
- `docs/workflow_specs/`
  放输出规则、风格指南、参考模板与工作流规范，主要约束 agent 和人的执行方式
- `docs/user_guides/`
  面向人类阅读
- `docs/exec_plans/`
  承担复杂任务计划与迁移记录

这两层最容易混淆，区别可以这样理解：

- `config/research_preferences.json`
  回答“当前项目应该重点关注什么”。这里放研究偏好、优先级和会影响推荐判断的背景信息。
  人类编辑入口在 `PROJECT_CONFIG.md` 的研究偏好同步段，这个 JSON 是运行时落地文件。
- `workflow_specs/`
  回答“开始生成内容后，应该按什么规则写”。这里放模板、风格、标签说明和执行规范。

一个更直接的判断方法：

- 如果内容更像“研究方向和偏好”，放 `config/research_preferences.json`
- 如果内容更像“输出格式和工作规则”，放 `workflow_specs/`

如果还要继续问“修改时到底先改哪边”，再看：

- `docs/workflow_specs/source_of_truth_matrix.md`

### 3.3 抓取与过滤层

- `crossref.py`
- `topics.py`
- `pipeline.py`

这里决定“什么论文进库，什么论文被丢弃”。

### 3.4 分析与生成层

- `llm.py`
- `article_summaries.py`
- `reporting.py`
- `deep_reads.py`

这里决定“输出写成什么样”。

补充说明：

- 监测、单篇总结、周报默认只围绕空间物理主线
- 深度解读是手动触发的，不是默认自动链路
- 深度解读对象以空间物理论文为主，但可以扩展到与主线研究相关的人工智能或其他支撑学科论文

### 3.5 输出与索引层

- 输出根目录由 `config/paths.json` 控制
- `article_index.py` 负责维护 `article_index/` 和相关回链

### 3.6 治理与维护层

- `doctor.py`
- `golden_eval.py`
- `real_case_eval.py`
- `harness.py`
- `entropy.py`
- `maintenance.py`

这里不直接生成业务内容，而是回答两个问题：

- 当前系统还能不能稳定运行
- 当前代码结构有没有继续失控

其中：

- `harness.py` 负责运行与评测 gate
- `entropy.py` 负责代码熵预算
- `maintenance.py` 负责“审核 -> 调整 -> 测试 -> 再审核”的维护循环

### 3.7 安装与分发层

- `scripts/build_macos_installer.sh` 从受控源码清单生成 macOS DMG，排除虚拟环境、运行态数据、私人路径和本机工件。
- `scripts/installer/macos/install_sciencemonitor.sh` 执行用户级部署、Python 环境准备、Ollama 安装/启动、模型拉取、启动入口生成和安装后自检。
- `scripts/installer/macos/configure_install.py` 只在安装副本中同步 provider 与模型到 `PROJECT_CONFIG.md` 和 `config/analysis.json`。
- 安装后程序位于 `~/Library/Application Support/ScienceMonitor/app`，用户入口位于 `~/Applications/ScienceMonitor`；仍沿用现有运行时配置和源码/运行态边界。

## 4. 当前几个重要边界

### 4.1 源码 vs 运行态

源码主要在：

- `src/`
- `tests/`
- `config/`
- `docs/`
- `scripts/`

运行态主要在：

- `data/`
- `log/`
- `tmp/`
- `.venv/`

### 4.2 文档参考 vs 文档控制

当前仓库里既有“真正控制程序”的文档，也有“描述目标风格”的文档。

最明确会被代码消费的文档包括：

- `PROJECT_CONFIG.md`
- `config/research_preferences.json`
- `config/templates/article_summary_template.md`
- `config/templates/daily_report_template.md`
- `config/templates/deep_reading_report_template.md`

其中：

- `config/templates/article_summary_template.md` 已经进入单篇总结的真实渲染链路
- `config/templates/daily_report_template.md` 已经进入周报的真实渲染链路
- `config/templates/deep_reading_report_template.md` 已经进入深度解读的真实渲染链路

更细的优先级和修改顺序，统一记录在：

- `docs/workflow_specs/source_of_truth_matrix.md`

## 5. 当前已知架构债

- 周报的 LLM 提示词、模板展示层和统计逻辑仍然是多层控制面，需要继续保持同步
- 多个核心文件体积过大，agent 阅读成本偏高
- 当前仍保留一个历史 import cycle：`article_summaries <-> llm`
- 计划系统是刚补上的，后续还要形成稳定使用习惯

这里的“架构债”指的是：

- 当前系统还能运行
- 但结构上不够清晰、稳定或不够适合长期演化
- 后续应逐步消化的修改项

可以把它理解为“后续要做、但不一定要立刻做”的结构性改进清单。

它不是说系统现在不能用，而是提醒我们：

- 这些地方目前还能工作
- 但以后继续扩展时，维护成本会越来越高
- 所以值得排期逐步修正

这些债务请优先记录到：

- `docs/exec_plans/tech_debt_tracker.md`
- 对应的活跃 ExecPlan

## 6. 监测范围、主题证据与批任务生命周期

`topics.outside_monitor_scope` 用研究对象语境排除已知跨学科同词误收录；pipeline 对历史数据库再次应用同一规则，不删除历史记录，手动深读不受此范围约束。周报主题由 reporting_support 统一确定成员，llm_contracts 传递并校验论文编号；错误绑定回退到成员自身总结。

`ollama_runtime.py` 管理总结批任务和周报的嵌套模型驻留；无实际调用不卸载，原 keep_alive=0 时在结束或异常时释放，显式常驻策略保留。token_monitor 记录 API 令牌及纳秒级耗时，供后续性能比较。

## 7. 全文来源补取

`article_source_cache.py` 负责兼容既有 source_v4 缓存；`full_text_discovery.py` 负责公开位置和严格题目匹配的 arXiv 预印本发现；`full_text_acquisition.py` 负责有预算的 PDF/HTML 获取、身份和正文校验、24小时失败冷却、来源诊断。`article_fetch.py` 组合这些能力，Crossref 故障不会阻断其他来源。

`full_text_cli.py` 的 fulltext 命令只补取项目来源缓存。`article_summaries.py` 在用户再次运行总结/周报时检查摘要级笔记是否可升级；补取失败继续复用旧笔记。成功升级改变 LLM 来源类型和文本签名，避免复用摘要级分析缓存。


每次 `generate_windowed_report` 都建立任务范围内的 `WeeklyChrome`。已有可用全文优先，`weekly_downloads.py` 按论文筛选本地 PDF。常规获取仍缺正文时，`publisher_browser.py` 为日常 Chrome 选择受信任的出版商链接，`wiley_tdm.py` 负责显式配置的 Wiley 订阅接口。每篇最多发起一次补取。下载与校验分开计数，`source_quality.py` 验证后才写入来源缓存。独立单篇、深读和 `fulltext` 无此任务上下文。

周报任务由 `config_ui_report_jobs.py` 按运行号保留唯一执行权。`weekly_controls.py` 通过状态文件和条件变量管理暂停、继续及停止。`run_events.py` 在操作边界检查请求，周报写入前进入收尾阶段，暂停时仍保持任务互斥和心跳。停止会释放当前任务的资源，保留已完成的单篇笔记和来源缓存。

面板空闲时，`weekly_pdf_inbox.py` 核对上次任务中的待补文件。`weekly_pdf_actions.py` 处理批量打开、手动上传和重建。服务器根据上次运行号、日期和窗口重新查询符合监测范围的论文，按首页身份匹配并验证正文。下载匹配本身不改周报。用户提交重建时只重新解读本轮匹配的目标，其余笔记仍经过版本和科学准入检查。待下载与已取得全文但分析失败的目标分开记录，后者可以用已校验缓存重试。面板重启后从当前输出目录对应的数据库记录恢复最近周报，旧会话凭据不复用。

Wiley TDM 显式环境变量优先，空值禁用，未设置时可从 macOS 钥匙串读取。状态页只检查条目。客户端只在准备请求合格 DOI 时读取并验证 UUID，只向初次 Wiley API 请求加入凭据。单篇无访问权限保留人工入口。明确的令牌拒绝或限流使该任务停止后续接口请求。

可选的 `ui_assets/chrome_helper` 通过用户点击生成的标记绑定当前面板任务。已鉴权的轮询传递短期请求，助手仅处理当前任务的公开论文地址，文件保存在本机下载目录。Python 根据文件内容匹配论文。需要用户介入的事项单列为 `manual_pdfs`，站点冷却、暂时超时与科学审核各自独立。未取得合格全文时保留摘要。

`summary_coverage.partition_summaries` 保留两组笔记。可用组进入证据选择。待复核组由 `report_review_notes.py` 校验来源记录并输出单独清单。两组共同提供回链和词云标签。失败和材料缺失另计。`weekly_diagnostics.py` 将抓取条数、来源限制、浏览器校验和实际分析结果分别写入报告。

范围判定统一于 `monitor_scope.py`，细分分类继续由 topics 管理。周报通过 `report_evidence.py` 的稳定论文 ID、原始总结片段和逐条 claims 取证；旧编号防线仍在 report_references。期刊集合与主题集合分开校验，report_batches 在容量不足时分批取证。首版使用摘录式结论，科学真实性仍受单篇材料与人工抽查约束。

run_events 贯穿抓取、来源解析、模型分析、写入和索引，UI 以 run_id 隔离工作线程并单独更新心跳。来源全文可用、摘要降级与分析区间完整性分开记录。source_backoff 只约束来源 HTTP，不改变模型 API；批内共享退避不跨进程持久化。

analysis_capacity 在容量允许时直接使用全部可用正文，超预算时按有偏移/哈希的区间切块。模型选择代码分配的片段 ID，代码取回原文形成可追溯证据，再按需分层汇总；块缓存可恢复，必要块失败或输出限长不写成完整成功。Codex 的正常文章压缩策略保留。

机器缺省值移至 config/defaults，静态配置说明与提示词移至 config/templates，动态控制、schema 和校验仍在 Python。summary_sources 负责来源转交；summary_coverage 保存正文哈希绑定字段和覆盖状态，回链更新不得删除笔记尾部。

周报准入由 `summary_coverage.py` 统一判定。逐篇结束、周报分组和直接调用分析引擎均检查复核版本、模型来源、关联清单、覆盖和终稿。程序审核或模型判读与人工核准分开记录。标签和引用可追溯性独立于综合资格。无合格输入时清除综合任务预留，仍写入待核清单并同步索引。

侧栏、总览、运行检查和周报、深读、人工中转、模型、路径与标签设置的静态布局在 `config/templates/render_*.html`，`prompt_assets.render_inline_asset` 负责展开；Python 仍提供已转义的字段和动作。

2026-11-19 后续复核修订：自动准入要求 scope=include，弱词 uncertain 不进入总结/周报，缺摘要可在更新补取后复判。report_evidence 对完整字段及每条引用执行等值校验；本地回退保留父字段。source_sections 提供保守区段和完整引用条目判定，analysis_capacity 分列科学证据/参考材料/失败覆盖并拒绝旧错误成功缓存。summary_work 只做本地规划，run_events 逐论文结清、匹配实际分桶历史，嵌套综合阶段不重复估时。

领域与覆盖二次修订：`monitor_scope.py` 是领域对象/关系证据的唯一代码入口；`topics.py` 使用同一准入决策作为锚点，主题映射仍以 `config/topics.json` 为准。`source_sections.py` 在完整区段证明参考属性，身份连同偏移、哈希、规则版本与原因传给分块/缓存/完成校验，科学章节不可降级。`analysis_capacity.py` 的 capacity-v5 拒绝旧 chunked 上层成功并重验可复用块；`summary_coverage.py` 复核笔记关联 manifest，失败回退保留旧文件且不夸大覆盖。验收见 `docs/user_guides/scope_coverage_round2_validation.md`。

周报网页正文由 `html_extract.py` 按文章主体和正文质量抽取，`article_source_cache.py` 按版本复验 HTML 缓存。超出单次容量的周报按组选择一次证据，再按成员分配；`report_evidence.py` 检查完整片段和预算，`reporting.py` 逐篇渲染并保留完整期刊索引。

## 本机全文总结

`local_ollama.py` 和 `task_model.py` 检查模型来源和身份。当 `article_summaries.grounded_brief` 和本机限制同时开启时，`scientific_brief.py` 通过 `analysis_capacity.py` 处理摘要或完整可用正文。程序保留原句坐标，分项检查量值和来源，再用单独的模型请求核对含义。`brief_reread.py` 重新检索原始材料并检查各栏语境和术语，`brief_title.py` 对照原题校验译名。未通过的句子重新提取和复核。复读规则、提示及题名版本参与缓存识别。部分字段仍缺失时只保存有证据的表述。单独的研究偏好匹配由周报执行。未开启简报时，`article_results.py` 为符合条件的全文选择 V10 写作与复核流程。`result_numbers.py` 和 `result_evidence.py` 处理量值与证据定位。写入时由 `output_guard.py` 检查快照。覆盖、证据支持及人工批准分别记录。
