# LLM Prompt Contracts

## 目的

这份文档用于把当前 `ScienceMonitor` 的 LLM 提示词契约从代码里“显出来”，方便审阅和后续治理。

它回答的是：

- 单篇总结、周报、深度解读分别把什么送进 LLM
- LLM 被要求输出什么
- 哪些规则仍然只存在于 `llm.py`

注意：

- 这份文档是审阅视图，不是运行时 source of truth
- 当前真正的 prompt 和 schema 仍以 `src/sciencemonitor/llm.py` 为准

## 当前 source of truth

- 本机五项简报的提示和结构由 `scientific_brief.py` 与 `config/templates/scientific_brief*.md` 共同定义。
- 常规单篇总结 prompt：`src/sciencemonitor/llm.py::_build_article_prompt`
- 周报 prompt：`src/sciencemonitor/llm.py::_build_report_prompt`
- 深度解读 prompt：`src/sciencemonitor/llm.py::_build_deep_read_prompt`
- 单篇总结 schema：`src/sciencemonitor/llm.py::_article_schema`
- 周报 schema：`src/sciencemonitor/llm.py::_report_schema`
- 深度解读 schema：`src/sciencemonitor/llm.py::_deep_read_schema`

## 单篇总结

开启本机五项简报时，`brief_extract` 从带原句编号的材料中提取中文题名、标签以及五个独立短句。每项最多引用两段。`brief_title_review` 根据原题校对译名。简单的响应关系由 `brief_title_roles` 分别翻译响应者和驱动因素，按原题的语法关系重组。改译或重组后交给 `brief_title_check` 单独核对，不获支持则回用原题。`brief_reread` 对五项初稿全部复读，除初稿所引原句外，重新检索主要数据、方法、结果及限制条件。每项可保留、补充或纠错。明确判错的句子不得经补写原样恢复。量值、日期、方向和引证范围检查通过后，`brief_check` 单独判断每句话能否由所列原句支持。缺项交给 `brief_repair` 改写。仍缺失时，`brief_lookup` 依据字段重新检索原始材料并选择单条证据。补写后仍缺失、跨栏重复或可能混淆研究对象时，`brief_focus` 只对相关项重新查证。五项组装完成后，程序再对照各自引文检查分组、上下限、比较对象及推测语气。触发时由 `brief_qualify` 在对应引文内重写，最多两次。对效率、准确率和误差率百分比，在原文中补查作者明确说明的上下限，订正时须直接引用限制原句。数据仅引图注时回到正文检索输入，需补全联合观测时可选用其他栏引用的原句或正文明确列出的联合数据，写入前必须对新数据项独立验证。复用时重查限制条件和已使用的校对模板版本。若模拟数据项仍缺失，最多再查两条作者直接声明的模拟对象与输入范围。新句全部经过 `brief_check` 和程序校验，引用编号必须来自相应请求触及的原句。结构化输出触及长度上限时，用精简指令自动重试一次，不能把截断片段当成完整回答。数据项不能只写模拟软件。遇到明确的采样差异或可能猜译的台站名时，相关数据项须重新取证。程序保存原文位置、原句和终稿校验信息。缺少依据的栏目不提供事实性陈述。偏好只用于后续周报选材。

### 常规单篇流程

引证和主张核查独立于逐项写作。候选主张按每组最多 7 项分批，反向核验时原句和修订句同组，编号回指原文偏移。推荐改写后只核验受影响的终稿，原审计保留在 `relation_audit.previous_scope`。本机周报输出使用实际栏目约束的 schema，无主题候选时返回空主题列表。每个栏目只可选取该栏目成员的完整片段。

### 输入边界

- 送标题、来源文本、期刊、日期、作者、主题标签；没有全文时只分析摘要
- 有全文时，`codex_local` 使用全文证据包并限制输入长度；其他后端（包括本地 `ollama_api`）送入完整可用正文，格式重试也保留正文
- 模型自身的上下文窗口和输出长度配置仍然有效；缓存版本区分本次全文策略
- 会带入当前用户偏好的优先主题和特别提醒

### 当前硬要求

- 只根据已提供元数据和来源文本判断
- 中文题目要更像研究笔记里的概括，不是英文标题直译
- 标签优先写成稳定、可统计的层级名词
- 常见 tag 必须优先归到 canonical：`SC/sudden commencement` 写 `事件/磁暴/急始`，`HILDCAA` 写 `事件/HILDCAAs`，`TIE-GCM` 写 `模型/TIEGCM`，`E-CHAIM` 这类模型写 `模型/E-CHAIM`，`NO/一氧化氮` 写 `对象/热层/成分`
- 不用 `交叉对比`、`趋势拟合`、`观测基准`、`模型调优` 这类宽泛动作词新造临时 tag；优先归到 `方法/统计研究`、`数据/数据对比` 或 `方法/误差估计`
- `F层/F2层` 这类宽泛层位通常写 `对象/电离层`；只有明确指向 `foF2/hmF2` 时才用对应 canonical
- 正文需要压缩研究问题、数据或仪器、方法和主要结论
- 摘要不足时必须明说信息有限

### 当前 schema

- `chinese_title`
- `tags`
- `body`
- `supplement`
- `recommendation`
- `one_sentence`

## 周报

### 输入边界

- 只送单篇总结结果，不送全文
- 输入包括期刊、标题、中文概括、日期、主题、标签、一句话总结、正文总结、补充信息
- 会带入当前用户研究偏好和特别提醒

### 当前硬要求

- 只能基于已有单篇总结归纳，不允许编造全文细节
- 输出要适合科研工作周报
- 先客观总结本周论文的主要方向、共性、交叉点和新的切入角度
- 再单独指出与当前研究偏好最贴近的内容，优先提醒热层密度、卫星影响、应用影响、业务化预报等方向
- `topic_insights` 应尽量对应具体科学问题，而不是只写“电离层”“热层”这类宽泛分类
- `daily_suggestions` 当前主要服务于“建议重点关注的事件或物理过程 / 对当前工作的可能启发”，不再是旧版泛泛建议区

### 当前 schema

- `overview_bullets`
- `daily_suggestions`
- `topic_insights`
- `journal_insights`

说明：

- 周报的最终 Markdown 结构现在由 `config/templates/daily_report_template.md` 控制
- LLM 这里只负责给周报中的“客观概览 / 重点关注过程 / 主题摘要 / 期刊摘要”提供分析块

## 深度解读

### 输入边界

- 送的是全文或全文级长文本
- 会带入题目、期刊、DOI、作者、发表日期
- 如果已有单篇总结，也会把相关单篇总结作为辅助背景送入
- 会带入用户研究重心和优先提醒方向

### 当前硬要求

- 必须体现研究判断，而不是复述摘要
- 要区分硬结论、次级结论、合理解释和仍需保留的部分
- 要覆盖研究动机、方法、关键结果、贡献、局限、可复现性和与已有工作的关系
- 大多数是空间物理论文，但也允许与空间物理主线相关的 AI 或其他支撑学科论文
- 空间物理论文优先用层级标签；AI 或交叉学科论文使用该领域自然、稳定、便于检索的标签
- tag 参照单篇总结口径：闭集优先、具体优先、父子压制、保守不脑补，标签是检索系统，不是论文观点摘抄
- `对象/` 只放实体、区域、系统、观测量或明确物理对象；抽象机制概念不能写成 `对象/物理机制/*`、`对象/能量转换/*`、`对象/过程/*`
- 地磁指数必须使用 canonical tag：`D指数` / `D index` / `Dst` 归一为 `#指数/Dst`，`K指数` / `K index` / `Kp` 归一为 `#指数/Kp`
- 仪器 tag 必须有论文实际使用该仪器或数据的证据；参考文献、会议名、背景介绍或相关工作中的偶然缩写不能触发 `#仪器/...`
- 一句话总述禁止“不是……而是……”式开头
- 不允许输出旧版区块名

### 当前 schema

- `chinese_title`
- `tags`
- `paper_type`
- `one_sentence_overview`
- `why`
- `how`
- `key_results`
- `contribution`
- `limitations`
- `reproducibility`
- `relation`
- `final_conclusion`
- `relation_to_my_work`
- `follow_up_questions`
- `needs_manual_review`
- `knowledge_position`

### Ollama 深度解读质量模式

`ollama_api` 在 `deep_read_quality_mode=true` 时使用独立增强链路，不影响 `codex_local`：

- 第一阶段使用 Ollama-only evidence v2 schema，拆分研究问题、引言空白、方法链、硬结论、次级结论、合理推论、待验证问题、贡献、局限、可复现性、与用户工作的关系和人工复核点。
- 证据预分析、最终报告和格式重试均保留完整可用正文，不再按字符预算抽取段落；`deep_read_final_max_chars` 作为旧配置兼容保留，不再限制 Ollama 正文输入。
- 如果本地质量审计发现输出过短、关键结果分层不足、列表格式错误或“直接相关”缺少证据，会触发一次 Ollama-only 修订。
- `codex_local` 仍使用上面的通用深度解读 prompt 和 schema，不调用 Ollama-only prompt/schema。

## 标签参考文件怎么理解

- `config/focus_tags.json` 是机器归一化和别名映射的 source of truth
- `docs/workflow_specs/hierarchical_tag_reference.md` 是人类阅读参考，不参与运行时匹配

所以：

- 机器要用的首选词表、canonical 命名、开放词表约束和候选记录路径，改 `config/focus_tags.json`
- 人想快速查“常用标签一般长什么样”，看 `docs/workflow_specs/hierarchical_tag_reference.md`

它不应该搬到 `config/`，因为它不是程序直接消费的运行时资产。

## 周报主题证据绑定

主题候选由 `reporting_support.report_topic_memberships` 统一生成，自动和人工提示词均给出各主题的论文编号。`topic_insights` 必须返回 `paper_indices`，且与指定集合完全一致。接收层拒绝未绑定或错配的分析并使用单篇总结回退。周报缓存版本提升，避免复用旧版未绑定分析。编号校验不能替代科学事实审核。

下载的公开 PDF（downloaded_pdf）和提供的 PDF 缓存（provided_pdf）与既有网页/本地 PDF 一样按全文材料处理；来源类型和正文签名参与单篇分析缓存键。公开副本可能是预印本，版本核对依赖保存的来源 URL，不把“全文”解释为“出版终稿”。


## 2026-11-19 证据与容量契约

静态要求从 `config/templates/*_prompt_requirements.md` 读取，深读静态 prose 从 `build_*prompt*.md` 读取；llm_contracts.py 继续生成元数据、动态字段与 schema。人工周报与自动周报使用相同的已有总结证据边界。

report evidence v1 使用 code-owned paper_id、topic_id、fragment_id、member_ids 和 claims；每条 claim 只能逐字摘自实际引用片段。主题全部成员与本条实际证据不同，期刊只允许其本刊成员。超容量时按区块分批，旧自由文本和 Paper 编号使用兼容防线及最终渲染检查。人工响应若证据无效会明确拒绝，原请求和旧有效响应保留。

capacity v3 为正文片段分配 ID，模型仅选择 ID/类别，代码取回原文。分块、聚合、修复保留必要输入与覆盖清单；必要块失败不完成替换。输出长度终止即使 JSON 可解析也不能本地强转成成功。来源文本/模型/分析签名/版本变化使块缓存失效，已有合法文章缓存不全库清空。UTF-8 字节预算是保守估计，包含 schema、系统开销、输出预留与安全余量。

### 2026-11-19 后续修订契约

周报 `report-evidence-v3-complete-selection` 要求 text 等于代码目录中的完整字段，每个引用均独立支持全文本。模型选择 fragment_id 并回传完整 text，本地校验拒绝截短/改词，不采用否定词黑名单。人工与分批请求使用同一契约，旧人工上下文须重建；不将旧错误文字静默改写为另一结论后宣称原响应合法。

容量契约为 `capacity-v4-section-coverage`。`source_sections.py` 提供保守章节/引用条目识别，`analysis_capacity.py` 持有偏移、哈希、ID、块证据校验及覆盖状态。科学/未知块空 facts 有且仅有一次选择修复；错误旧 reference_only 缓存重做，合法块可恢复。全文文章缓存 article_v9、深读 deep_read_v9、周报 report_v12 选择性失效，普通短摘要缓存保留；旧短摘要键下的 v3 chunked payload 仍按覆盖版本拒绝。

选择模式：模型优先返回合法 evidence ID 并令 text 为空字符串，由代码取回完整字段；非空 text 仍必须等于每个引用的完整字段，错误非空文本不会被静默替换。schema 保留字符串字段，兼容严格 JSON provider 和已存在完整摘录响应。
