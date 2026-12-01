# 计划：2026-11-19_周报可靠性复核缺陷修订与自验收

## 目的 / 大图景

修复上一轮周报可靠性优化完成后独立审核复现的 4 个缺陷，并建立“失败复现 → 修复 → 边界复核 → 集成验证 → 确认完成”的闭环。

用户要求将本计划交给新对话中的 GPT 6.1 sol 执行，修完后由执行模型自行检查，确认没有本轮范围内的未解决问题再宣布完成。本计划必须可独立执行，不依赖原聊天记录。编写本计划的对话只修改计划和治理看板，不实施业务修复。

“确认完成”指下文所有验收项有实际证据、没有未关闭的本轮缺陷；不代表能证明软件不存在任何未知问题。不得仅凭测试全绿、代码已写好或旧计划已归档宣布完成。

## 背景与定位

### 接手阅读

1. 按根目录 AGENTS.md 的启动顺序阅读项目文档。
2. 阅读本计划全文及 `docs/exec_plans/completed/2026-11-18_weekly_report_reliability.md`、`docs/user_guides/weekly_report_reliability_validation.md`。
3. 阅读 `docs/workflow_specs/source_of_truth_matrix.md`、`report_review_rules.md`、`llm_prompt_contracts.md`，核对展示模板与真实 Python 校验链路。
4. 阅读 harness 总览；测试业务输出时遵守 `docs/user_guides/agent_skill_usage.md`。文中源码简称均位于 `src/sciencemonitor/`。

### 复核基线

- 2026-11-19 独立审核重新运行全量测试：**461 passed、47 warnings、36.26 秒**。告警为既有弃用提示。
- ExecPlan 检查、docs review、git diff --check 均通过。
- 上轮实现存在隔离回放、真实 PDF、实际面板冷/热运行证据；不是只写了完成说明。
- 维护预算相对 HEAD 虽有差异，但与上轮 `tmp/weekly_reliability/initial.patch` 的任务开始状态一致，不能把既有差异误报为本轮放宽预算。
- 下列 4 项由额外边界输入复现，现有 461 项测试没有覆盖。它们不是“尚无证据的可能风险”，但也不能据此断言之前的真实报告已经出现相同错误。
- 当前工作区包含大量尚未提交的历史改动和新增模块。保留当前工作树，禁止 reset、覆盖或清理无关改动。执行时重新记录基线，不把上述旧测试结果当作修复后结果。

### 缺陷清单

| ID | 严重性 | 已复现行为 | 根因入口 | 上轮步骤 |
| --- | --- | --- | --- | --- |
| B1 | High | 否定证据可以被截成肯定结论并渲染链接 | `report_evidence.py::validate_claims` 使用子串包含 | S5 |
| B2 | High | 无领域锚点、scope=uncertain 的月球矿物学样例仍被 full 来源保留 | `topics.py::should_keep`、`pipeline.py::_should_drop_paper`、历史读取只排除 exclude | S2 |
| B3 | High | 含研究结果及三条 DOI 引用的正文被认作纯参考文献，空证据被接受 | `analysis_capacity.py::_reference_material/_request_selections/_valid_cached_evidence` | S6 |
| B4 | Medium | 已有充足模型耗时样本仍持续显示估算中 | `run_events.py` 的规划键与分桶样本键不一致 | S3 |

### 最小复现输入与当前结果

**B1：** 原始 `one_sentence` 和 `body` 均为 `观测并未发现热层密度增加30%。`。模型 claim.text 为 `热层密度增加30%。`，evidence 指向上述原始片段的真实 paper_id/fragment_id。当前 validate_claims 返回 accepted、无 issues；render_claims 输出肯定句和有效论文链接。

**B2：** 使用已配置的 `full` 来源（如 jgr_space_physics），标题为 `Operational performance of an optical camera for lunar crater mineralogy`，摘要为 `The camera was operational during observations of lunar craters and mineral composition.`。当前 scope 为 uncertain，两个领域锚点均 False，主题为 thermosphere/space_weather/methods_models，should_keep=True，_should_drop_paper=False。这是合成边界样例，不冒充真实论文。它暴露弱词仍能单独触发保留，不能仅补这条标题黑名单。

**B3：** 使用以下文本，令模型替身返回 `{"facts":[]}`：

```text
Results: Satellite measurements show thermospheric density increased by 30%.
Discussion: These results differ from Smith (2020) https://doi.org/10.1/a, Lee (2021) https://doi.org/10.1/b, and Wu (2022) https://doi.org/10.1/c.
```

当前 `_reference_material` 为 True，`_request_selections` 返回 `facts=[] / reference_only=True`，没有要求重试或报未完成。后续块完成统计也依赖同一判断。

**B4：** 剩余任务为 model_analysis=2、note_write=2、report_synthesis=1、index_sync=1；历史样本实际键为 `model_analysis|small`，有 5 个样本，其他操作也有至少 2 个样本。当前 eta 仍为 unknown；完成首个 small 模型操作后通用 model_analysis 尚余 1，仍无法匹配。现有测试手工注入 `model_analysis` 样本，与生产事件实际生成的键不同。

## 工作范围

- B1：证据 catalog/校验/渲染、自动与人工 prompt/schema、缓存及人工导入兼容、相关回归测试。
- B2：研究对象决策、弱词分类、补摘要后的决策、新抓取和历史业务队列、排除/待定统计与正负例测试。
- B3：区段识别、分块与空证据处理、覆盖 manifest、块缓存及上层分析缓存兼容、失败恢复测试。
- B4：运行事件、规划与耗时样本、复用/升级/失败分支工作量调整、UI 展示及真实事件回放测试。
- 必要文档及治理记录：本计划、GovernanceBoard、验收记录、对应 workflow specs 和 source-of-truth 矩阵（职责变化时）。

## 非目标

- 不重新实现上一轮所有功能，不全量迁移历史笔记，不修改私人 vault 或生产数据库内容。
- 不切换 provider，不取消非 Codex 完整可用正文策略，不以节省成本为由静默截取。
- 不以关键词黑名单代替范围决策，不以一条 prompt 代替本地校验，不用多轮模型调用掩盖确定性缺陷。
- 不清空全库缓存，不无条件接受旧 reference_only 结果，不放宽 entropy 预算或测试期望。
- 不要求额外模型/子代理，执行模型可自行完成独立复核；不自动提交、推送、打 tag 或发版。

## 进度

- [x] R0 记录当前基线，为 B1–B4 建立修复前失败的回归测试。
- [x] R1 修复完整证据结论边界及所有消费入口，验证 B1。
- [x] R2 修复弱词与 uncertain 范围决策，验证 B2 及正例保留。
- [x] R3 修复混合正文/参考材料识别、缓存与覆盖完成性，验证 B3。
- [x] R4 修复 ETA 规划、样本匹配及剩余工作量，验证 B4。
- [x] R5 以审查者视角检查最终 diff，并补独立边界/交叉路径验证；发现问题继续修复。
- [x] R6 完成最终集成与适用 gate、填写验收矩阵，确认无本轮未解决项后归档。

### 可恢复交接状态

- 当前：R0–R6 全部完成并归档。最终 default 525 passed、Golden 3/3、UI/output、真实 fixtures 4/4；最终验收矩阵全部填实。详见验收记录。
- 下一步：本计划无剩余任务。正式发版另按 release_checklist 执行，本轮不自动发布。
- 各步测试通过才勾选，不预先勾选“预计能通过”的检查。
- 每次停止前更新此段和记录表，标明最近修改、测试结果、剩余问题及下一条可执行动作。
- 同一对话中有能力继续时，继续到 R6；不要只完成 R1 就把整个任务交回用户。

| 日期/步骤 | 修改文件与行为 | 红测/绿测及复核证据 | 未完成项/下一步 |
| --- | --- | --- | --- |
| 2026-11-19 / 建立计划 | 本计划及 GovernanceBoard | 文档验证见末节 | R0 |
| 2026-11-19 / R0–R4 | 完整字段取证、领域准入、区段/缓存覆盖、操作预留和分桶 ETA | R0 461 passed；四项红测；阶段 160 passed 及扩展边界 | R5 |
| 2026-11-19 / R5 | 自查修复跨行 fallback、引用结构、异常字段、重试消耗未来预留 | r5_red / r5_verified、64 项本轮长期回归 | 全 finding 关闭 |
| 2026-11-19 / R6 | 真实 PDF 后记修复、真实模型科学复核、隔离回放和校验工具输出隔离 | default 525 / Golden 3/3；UI/output 通过；真实 4/4；117 链接 | 已核对并归档 |

## 计划中的工作

1. 把已复现缺陷变成持久回归测试，明确正确行为。
2. 按 R1–R4 增量修复，兼顾新生成、旧缓存、人工导入与历史队列。
3. 切换审查视角重新检查真实调用链，构造不照抄修复实现的边界输入。
4. 在最终代码状态运行适用检查，记录证据，再决定是否关闭和归档。

## 具体步骤

### R0：基线与失败测试

1. 阅读规定文档，记录 git status/diff，确认上轮改动仍存在。可把审阅所需差异快照放项目 tmp，不提交运行态材料。
2. 运行相关已有测试，必要时全量基线；已有失败单列，不能归咎于本次或忽略。
3. 在既有 `tests/test_report_evidence.py`、`test_weekly_reliability.py`、`test_analysis_capacity.py`、`test_run_events.py` 等合适位置补 B1–B4 测试；复杂夹具可新增独立文件。
4. 先验证新测试在未修代码上失败，记录失败断言。断言应检查业务结果，不只是内部函数被调用。
5. 测试只使用临时根目录、固定假时钟、可控模型/HTTP 替身，不修改生产配置，不依赖网络、Ollama 是否在线或私人笔记。

验收：4 个问题均有对应红测；样例标为合成边界或真实来源，不伪造观测证据。

### R1：完整结论与引用安全（B1）

入口：`report_evidence.py` 的 evidence_catalog/validate_claims/render_claims/validate_imported_evidence，`report_batches.py`、`llm_contracts.py`、`llm.py`、`chatgpt_web_manual.py` 与最终报告渲染。

1. 禁止任意子串被当作独立科学结论。优先让模型选择代码持有的完整片段 ID，由代码取回原始文本；若为兼容保留 claim.text，必须与允许的完整片段一致，不能仅检查包含关系。
2. 保留否定、条件、适用范围、比较对象和数量单位。空白、PDF 排版等有限归一化不得改变词语或语义；不要写否定词黑名单作为核心解法。
3. 检查片段生成本身：中英文句子、小数、缩写、换行、分号、括号和跨行限定语，不应因机械分割变成不带限定的结论。必要时保留完整父片段，不为长度短强行删上下文。
4. 每条展示引用都应支持该条结论。当前多个 evidence 中“任意一个支持即可”的逻辑需复核，防止额外挂上不支持结论的论文；不支持的额外引用不得继续渲染。
5. 统一覆盖新响应、缓存命中、人工导入、直接构造 ReportAnalysis 的最终渲染。违规结果有明确原因，局部回退仍只用合法同组材料。
6. 版本化相关契约和缓存；旧错误 payload 必须重校验或拒绝，不能因缓存升级遗漏人工响应。无关单篇缓存保留。不能默默把旧错误文字改成另一个结论后宣称原 payload 校验通过。

必测：本计划否定反转；删掉“仅在磁暴主相”“在北半球”“在模型假设下”等限定；英文 not/no evidence；原完整否定句合法通过；空白归一化；合法 ID 配错结论；正确结论附加不支持的引用；缓存/人工导入/最终 Markdown 一致。

验收：原始反例被拒绝或通过显式规范化输出完整原句，最终报告不会出现被截短的肯定结论；合法证据仍可使用。记录可追溯性护栏的边界，不声称解决所有跨句科学推理。

### R2：范围决策闭环（B2）

入口：`monitor_scope.py`、`topics.py`、`pipeline.py` 的抓取/补摘要/历史读取路径、必要的 `config/topics.json`。

1. 核对 should_keep 和 _should_drop_paper 的组合结果，不能只单测 monitor_scope_decision。明确哪些词是弱匹配，不能独立建立空间物理研究相关性。
2. `full` 是来源抓取/保留策略，不能把“明确无领域证据却命中 operational”等弱词的论文自动视为相关。修正研究对象与主题分类的使用关系，不只扩写 SUBJECTS 标题名单。
3. 对 uncertain 区分材料不足与充分材料仍不相关：缺摘要时允许补取后复判；充分材料只有弱词时，应排除或进入明确的待定队列，不默认送入昂贵全文/模型分析及正式周报。
4. 保持真实空间物理正例，避免把“所有 uncertain 都永久删除”作为修复。必要时解释可信来源、缩写及摘要缺失的保留/待定策略，并使其可测试。
5. 新抓取、历史数据库进入总结、周报统计、missing-source 列表使用一致决策；保留历史数据和旧笔记。手动深读范围不随之收紧。
6. 排除/待定原因可见，记录规则版本；变更范围造成的成员变化逐篇解释，不伪造原始 36→34 数量断言作为通用规则。

必测：完整最小 B2 样例；换标题表述但同一研究对象；只命中 operational/prediction/裸 scintillation；full/topic_filter/watchlist；先无摘要后补到相关摘要；先无摘要后补到无关摘要；JENI、行星磁层、GNSS 闪烁、卫星阻力、月球任务引发电离层扰动、脉冲星观测地球电离层；历史记录仍存在；手动 AI 深读不受影响。

验收：B2 样例在真实抓取判定链和历史业务读取链均不进入自动分析；正例集无误杀，待定可恢复，统计与实际队列一致。

### R3：正文区段、空证据与完成状态（B3）

入口：`analysis_capacity.py` 的 split_source/_source_fragments/_reference_material/_request_selections/_valid_cached_evidence/_prepare_chunks/complete_manifest，上层 llm 文章/深读缓存。

1. 年份数和 DOI 数只能作为辅助信号，不能证明整个块是纯参考文献。参考材料判定需要可信章节位置/结构与全部片段类型的支持。
2. 尽可能先识别源文本区段再切块，保留区段及偏移元信息；“Results + References”混合块应拆分或作为科学块处理，不能整体豁免。无标题、标题误识别或正文提及 References 时保守处理。
3. 科学块或不确定块返回空 facts：至多执行既定有界修复，仍失败则 IncompleteAnalysis，并保留旧可用笔记。纯参考块可不产生科学结论，但需要独立、可解释的参考材料状态。
4. 覆盖统计区分正文已分析、确认的非科学后记/参考材料及失败/未知。不能因为输入区间已发送就把遗漏科学证据的块标成完整成功。
5. 同步收紧缓存读取。旧 reference_only 块重新判定；旧完成 manifest、文章/深读成功缓存不能让修复被绕过。版本化受影响键或做严格兼容验证，不清空全部缓存。
6. 保持失败恢复：合法已完成科学块可复用，错误 reference_only 块必须重做；最终聚合仍消费所有成功科学块证据。旧摘要/全文总结不被失败结果覆盖。

必测：本计划 Results/Discussion+三 DOI；科学段后紧接 References；纯参考文献；无标题引用列表；正文提到参考文献；不足三条参考项；有标题但含科学结果的混合块；空证据修复失败；缓存投放旧错误 reference_only；覆盖 manifest 与最终笔记不伪报成功；中断后只重做失效块。

验收：最小反例不能以 reference_only 成功通过，真实纯参考块仍可处理；错误旧缓存无法绕过；全路径失败时保留旧输出，恢复后覆盖状态正确。

### R4：ETA 规划与实际事件一致（B4）

入口：`run_events.py`、`article_summaries.py` 的本地队列规划、`pipeline.py` 的多阶段 plan、`config_ui_report_jobs.py` 和 UI 展示。

1. 统一计划、当次样本和历史样本的操作键。可在已知输入规模时规划同一 bucket；未知输入规模时用有依据的聚合范围，或明确未知原因，不能永久查询生产中不存在的样本键。
2. 自动生成历史模型耗时事件，读回 _history 再计算 ETA；禁止仅手工注入 model_analysis 样本来证明修复。
3. 队列规划纳入复用开关、摘要升级开关、成功全文缓存、失败冷却及模型分析缓存。开关关闭或命中缓存时取消不会执行的工作，不发额外网络请求来估算。
4. 检查 update + report 的嵌套规划是否重复累加 report_synthesis/index_sync；总结单独运行不能永远残留一个不会执行的周报任务。
5. 对多块分析、重试、跳过、失败和暂停动态调整剩余工作。父操作如 report_synthesis 包含 model_analysis 时不能重复计算相同耗时；剩余工作不可为负，终态无虚假待办。
6. 只有足够可比样本才显示时间范围；不同模型/provider 的样本不混用。低样本 unknown 是正确行为，但不能用统一 unknown 掩盖样本匹配缺陷。

必测：实际分桶事件生成/落盘/重载；相同输入第二轮有合理 ETA；输入 bucket 未知的退路；不同模型不混用；热缓存零模型工作；摘要升级关闭、冷却命中不留假来源任务；重试和分块计数；daily 嵌套规划；失败/终态清理；假时钟下 UI 不展示旧任务 ETA。

验收：有真实同类历史样本且工作量可确定时能显示范围；缺样本时明确 unknown；已完成/跳过的工作不再计入剩余时间。测试不要求现场网络情况下达到固定误差百分比。

### R5：修复后独立自查，发现问题继续修

执行模型在完成 R1–R4 后，暂时停止编写功能，以审查者视角重新读取最终 diff 和消费链路。无需调用其他模型；“自己检查”必须有可审阅记录，不能只写一句已自查。

1. 对每个 B 项回答：输入从哪里进入？哪个入口可能绕过？缓存是否再验证？失败如何影响旧输出？最后写出的数据能否违背不变量？
2. 使用至少一组未参与最初实现的新边界输入复核每个 B 项，例如另一种否定/限定表达、不同标题的弱词负例、无标准标题的混合区段、不同操作顺序的 ETA 事件。
3. 检查交叉情形：B2 排除后 B4 工作量是否同步减少；B3 分块失败后 B4 是否留假待办；B1 回退是否仍生成合法链接；旧成功缓存是否使 B1/B3 修复失效。
4. 检查 malformed/null/空列表等输入处理，不让局部模型格式异常绕过验证或把整批无谓终止。发现与本轮改动有关的问题，补测试、修复并重跑受影响检查。
5. 从真实报告或已有合法样例中抽查有效正例，避免用“拒绝全部结论/所有待定论文/所有参考块/所有 ETA”取得绿灯。
6. 逐项记录审阅对象、输入、预期、实际、结论与证据位置。未通过项写为 finding，不能直接改预期使其消失。
7. 最终 diff 检查不能机械以 HEAD 为本轮起点：对照 R0 差异快照，保留并区分既有工作。

验收：四项独立边界检查、交叉链路检查及正例检查都有记录；本轮相关 finding 全部关闭或继续保持计划 active。不得把这些核心问题改写为“长期优化”后归档。

### R6：最终验证与完成判定

1. 在隔离运行态与输出中运行一轮覆盖 B1–B4 的集成回放，检查最终报告/笔记、缓存命中再运行、失败恢复及进度状态。隔离数据、日志、UI 状态和输出，不只隔离 vault。
2. 若 R1/R3 改变模型选择契约或 prompt，使用本机现有 Ollama 至少完成一个有效结论生成和一个包含正文/参考材料的真实来源分析验证；不重跑全部生产周报。服务不可用时记录未验证项，不能冒称真实链路通过。
3. 按下方矩阵运行全量测试、golden、适用 harness 与真实 fixtures。任何修复后再发生代码变化，都补跑受影响测试；最终记录对应的是最终代码状态。
4. 更新相关 workflow specs/用户说明和验收记录，明确这是对上轮“全部完成”结论的补充修正。保留旧验收历史，不能把旧记录改成仿佛从未有过缺陷。
5. 填满最终验收矩阵，逐条检查完成条件。存在 failed、blocked、not run 或缺少关键证据时，计划留在 active，明确待办与原因。
6. 全部条件满足后才能勾选 R6，补结果复盘，将本计划移到 completed，更新 GovernanceBoard 关闭对应阻塞项。
7. 最终向用户报告修复内容、测试与自查结果、真实验证范围及仍存在的通用局限。不要宣称“绝对没有任何 bug”。

## 发现与意外

- 2026-11-19：上轮 461 项测试全绿仍未覆盖这四个已复现边界，故本轮将行为回归与独立自查作为完成条件。
- 2026-11-19：B2 测试样例为合成输入；B1/B3/B4 均为真实函数执行的边界复现，不是生产报告错误事件。
- 2026-11-19：B4 还需核对关闭升级时仍规划来源工作、嵌套 plan 重复累加等相邻路径；这些是待核查点，不预先写为已证实缺陷。
- 执行者追加新发现及其证据、影响和解决状态。

## 决策记录

- 新建后续修订计划，保留上一轮归档与验收历史；GovernanceBoard 恢复当前阻塞项。
- 修的是可重现正确性问题，不把所有科学语义审核扩大为本轮目标。
- B1 采用完整证据单元约束；B3 采用区段来源和混合块边界约束；不通过额外猜测补齐缺失事实。
- B2 保留材料不足时的可恢复性，不采取永久删除全部 uncertain 的捷径。
- B4 保留低样本 unknown，但要求已有真实同类样本时可用，并清理不会执行的工作。
- 执行者可调整具体实现，不得删减四项验收目标；调整须在此说明证据和兼容取舍。

## 结果与复盘

B1–B4 已按红测→修复→独立边界→交叉路径→真实服务/最终 gate 闭环，细节见 [后续验收记录](../../user_guides/weekly_reliability_bugfix_validation.md)。B1 使用完整字段/逐引用等值及 ID 选择；B2 对 weak uncertain 停止自动分析且补摘要可恢复；B3 结构确认参考材料、严格块缓存和完整性判定；B4 用真实分桶样本和逐论文预留、重试及嵌套结清。

新增 64 项长期回归；自查发现的跨行回退、作者格式误判、非标量字段、重试消耗后续预留以及真实 PDF 后记边界问题均关闭。科学语义抽查仍必要：真实模型一度混淆长期地磁极漂移与即时磁暴变化，已拒绝并由实际服务按复核反馈纠正后才更新两篇 summary fixture。

既有工作树及维护预算保留，不清空缓存、不迁移私人笔记、不提交或发版。早期既有测试/Golden 重绘私人输出三张测试词云，未改写私人报告/笔记；该例外已记录，并修复输出隔离及添加哨兵回归。无法证明这些图片的任务前内容，不以“全部测试通过”隐去副作用。

## 验证

### 本次计划落盘

- 2026-11-19：git diff --check 通过；项目 ExecPlan 结构检查和 docs review 均 overall=ok、issues=0；识别为 7 个待办、0 个完成。
- 2026-11-19：治理链接、引用文件存在性及 R0–R6 待办完整性检查通过。
- 本次只验证计划文档，不把旧的 461 passed 计为本计划修复通过。

### 实施后的验证矩阵

所有命令从仓库根目录运行，业务回放使用隔离路径；不在生产输出执行自动修复/迁移。

| 范围 | 检查 |
| --- | --- |
| B1 | `tests/test_report_evidence.py`、`tests/test_weekly_reliability.py`、`tests/test_reporting.py`、`tests/test_llm.py`，以及新增缓存/人工导入边界测试 |
| B2 | `tests/test_topics.py`、`tests/test_pipeline.py`、`tests/test_report_quality_regressions.py`、`tests/test_weekly_reliability.py` |
| B3 | `tests/test_analysis_capacity.py`、`tests/test_llm.py`、`tests/test_article_summaries.py`、相关深读测试及新增缓存恢复测试 |
| B4 | `tests/test_run_events.py`、`tests/test_config_ui.py`、`tests/test_weekly_integration.py`、`tests/test_pipeline.py` |
| 最终代码 | `./.venv/bin/python -m pytest -q`、`git diff --check` |
| 输出契约 | `./scripts/run_science_monitor.sh golden-eval`、`harness-check --profile default` |
| UI/输出 | `./scripts/run_science_monitor.sh harness-check --profile ui`；隔离非空输出的 `harness-check --profile output` |
| 真实案例 | `./scripts/run_science_monitor.sh real-eval --check-fixtures`，先核对其隔离运行参数及数据来源 |
| 治理 | `./scripts/run_science_monitor.sh doctor --consistency-only`、`entropy-check`、`harness-audit --no-write-report` |

表中未写脚本前缀的治理命令同样通过 `./scripts/run_science_monitor.sh` 执行。default harness 包含已运行检查时可复用同一最终代码状态的证据，避免无意义重复。

输出 gate 的 empty 不算成功验收；真实 fixtures 不因失败而自动更新；确需更新先逐项说明新行为为何正确。正式发版不在本轮，未来另执行 release checklist。

### 最终验收矩阵（全部必填）

| 验收项 | 必须看到的结果 | 实际测试/产物与结论 |
| --- | --- | --- |
| B1 反例及正例 | 否定/条件不丢失；完整合法结论保留；每条引用支持结论 | 通过：否定/条件/英文/空白及错误附加引用；完整字段与合法 ID 选择保留。64 项专项及 test_report_evidence。 |
| B1 全入口 | 新生成、缓存、人工导入、直接渲染均无绕过 | 通过：生成/缓存/人工上下文版本/直接 Markdown 共同校验；真实 Ollama 合法结论与链接。 |
| B2 决策闭环 | 弱词负例不进入模型；补摘要可恢复；领域正例保留 | 通过：full/topic_filter/watchlist 弱词负例；补摘要恢复及全部指定领域正例。 |
| B2 全入口 | 新抓取/历史队列/统计一致，旧记录不删除 | 通过：抓取/历史/缺来源队列一致；回放 2 条历史保留、1 条准入；无无关论文模型调用。 |
| B3 科学块 | 混合/未知科学块空证据不能计成功；纯参考区可正确处理 | 通过：Results/Discussion+DOI、无标题/混合/纯参考/空证据；真实正文+参考样本 6 条有效证据。 |
| B3 缓存与恢复 | 旧错误成功缓存失效，合法块复用，失败保留旧笔记 | 通过：旧错误 reference_only 重新分析、合法块复用、旧小块上层缓存拒绝；失败笔记字节保留，恢复 complete。 |
| B4 真实事件样本 | 落盘重载的分桶样本可驱动 ETA；低样本正确 unknown | 通过：真实分桶事件生成→落盘→重载→ETA；不同模型及低样本/未见指定桶为 unknown。 |
| B4 工作量 | 复用/升级关闭/冷却/失败/分块/嵌套无假剩余或重复估时 | 通过：复用、升级关闭、冷却、分析缓存、失败/重试/分块/daily 嵌套/UI 新旧任务；终态无虚假操作剩余。 |
| 独立自查 | 每项至少一组新边界、正例及交叉链路检查，无未关闭 finding | 通过：审查及新增输入/正例/交叉路径见验收表；全部核心 finding 关闭，final_source.diff 对照 R0。 |
| 真实集成 | 隔离产物与缓存二次运行通过；模型契约变动有实际服务验证 | 通过：replay_project_v3 冷热/失败恢复，实际 Ollama 完整结论与混合材料；真实 fixture 4/4。 |
| 最终 gate | 最终代码状态的适用检查通过，未更新错误基线或放宽预算 | 通过：default 525 passed / Golden 3/3、UI、非空 output、doctor、entropy、audit、diff；未放宽预算。 |
| 文档与完成状态 | 验收记录、GovernanceBoard 与事实一致，全部完成后才归档 | 通过：后续验收记录保留旧历史；早期测试图片副作用明确记录并修复隔离，勾选/归档在最终检查后执行。 |

R0 证据：`tmp/weekly_bugfix/initial.patch`、`baseline_hashes.json`、`baseline_tests.txt`、`red_tests.txt`。快照 Python 文件使用 .snapshot 后缀避免 pytest 重复收集；首次收集错误已排除，重新运行得到上述基线。

R1–R4 证据：`r1_verified.txt`（160 passed）、`r34_extended.txt`（54 passed）、`cache_hardening_tests.txt`（62 passed）。阶段使用完整字段契约 v2；最终升级为 v3 ID 选择/完整字段兼容，capacity-v4、full article_v9/deep_read_v9/report_v12 选择性失效；摘要缓存不全量清空。研究对象 uncertain 只允许补摘要再判，不进入自动业务；历史记录和手动深读保留。按论文预留操作在复用/失败时结清，父周报耗时不重复计子调用。

最终归档检查（2026-11-19）：全部验收项通过；default_accepted 525 passed / 51 warnings / 27.13s，Golden 3/3；ui_accepted 功能/视觉通过；output_accepted 实扫 3 个业务文件；真实 fixture 4/4；doctor_accepted、entropy_accepted（26630/26637）、audit_accepted 与 diff 均通过。生产论文记录/私人笔记未改写；早期重绘三张测试词云的副作用及最终隔离修复已明确记录。pending JSON/Markdown、预算在最后 CLI gate 结束后逐字恢复为 R0；不提交/推送/发版。归档后的计划与 docs 检查见 archive_verification.txt。
