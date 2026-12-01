# 计划：2026-11-19_领域筛选与正文覆盖二次修订

## 目的 / 大图景

交给 GPT 6.1 sol 执行。本计划包含完整背景，不需要读取原聊天。按 R0–R6 完成修复、回归、自审和验收；仅在所有必需验收项有证据且没有本轮未解决的实质缺陷时，才声明完成并归档。

目标是同时保证：科学正文不会因引用形态被跳过并伪报完成；明确属于空间物理的论文不会因词表缺口或否定研究结果被漏掉；此前修好的无关论文过滤、完整证据摘录和 ETA 不回退。

“完成”指本计划列明的行为、边界和验证通过，不代表数学上证明所有未来输入绝无 bug。不可把未执行、被环境阻塞或只验证了替身模型的检查写成真实模型通过。

## 背景与定位

仓库：`<project>`。从仓库根目录运行以下命令。启动时仍按 `AGENTS.md` 阅读顺序建立上下文，并读 `docs/workflow_specs/source_of_truth_matrix.md`、`docs/workflow_specs/report_review_rules.md`、`docs/user_guides/harness_governance_overview.md`。

前序记录：

- `docs/exec_plans/completed/2026-11-18_weekly_report_reliability.md`：首轮可靠性改造。
- `docs/exec_plans/completed/2026-11-19_weekly_reliability_bugfix_followup.md`：B1–B4 修复。
- `docs/user_guides/weekly_reliability_bugfix_validation.md`：前序验收与已知副作用。
- 2026-11-19 独立复核：全量测试 **525 passed, 51 warnings, 29.49s**，`git diff --check` 通过；原四个反例通过，但下列新边界仍失败。该测试数是历史基线，不是本轮必须机械匹配的数字。

| 编号 | 严重度 | 已复现问题 | 主要入口 |
| --- | --- | --- | --- |
| C1 | High | Results 内的叙述段落以作者年份开头、DOI 结尾时，被当作 references_only 跳过，最终仍 complete | `source_sections.py`、`analysis_capacity.py`、上层文章/深读缓存 |
| C2 | High | 太阳高能粒子、磁尾等明确领域对象缺失于强制准入词表；主题正确但 full 来源仍丢弃 | `monitor_scope.py`、`topics.py`、`pipeline.py`、`config/topics.json` |
| C3 | Medium | 摘要出现 not/without/previous 等词就整句删除，否定科学结果被当作无领域证据 | `monitor_scope.py::monitor_scope_decision` 与同一业务筛选链 |

行号会变化，以函数名定位。此轮承接的是 C1–C3，不能误写成重复实现前序 B1–B4。

## 工作范围

- C1：区段识别、区段身份传递、切块、模型选择、缓存校验、完成状态及上层复用；必要时调整 `article_source_text.py`，以避免清洗阶段先丢掉正文。
- C2/C3：领域证据、研究对象、否定关系、主题分类与新抓取/历史总结/周报统计/missing-source 队列的一致性。
- 测试：优先新增 `tests/test_scope_coverage_round2.py`，并按实际接口变化调整现有相关测试；保留前序反例。
- 文档：本计划、`GovernanceBoard.md`、新的 `docs/user_guides/scope_coverage_round2_validation.md` 及 docs 索引。行为契约变化同步相应 workflow specs；source of truth 或架构变化再同步 `AGENTS.md`、`ARCHITECTURE.md`、矩阵和必要的模块地图。

## 非目标

- 不发布、不推送、不清空全部缓存、不清理无关工作区改动，不删除历史论文/笔记。
- 不改研究偏好来缩窄“空间物理”的定义；研究优先级不等于学科准入范围。
- 不把所有主题关键词直接提升为领域证据，也不恢复 full 来源无条件放行。
- 不用模型对每条论文做昂贵的领域判断来替代可测试的确定性规则。
- 不为通过验收提高维护预算、削弱断言或直接刷新 golden/真实 fixture。
- 本轮默认在隔离目录回放，不直接修改私人 Obsidian 输出库；也不需要大规模真实模型重跑。

## 进度

- [x] R0：记录当前工作区基线、建立隔离环境，三项反例红测成立。
- [x] R1：修复 C1，章节身份、缓存和完成状态全链路一致。
- [x] R2：修复 C2，明确领域正例保留、弱词负例仍拦截。
- [x] R3：修复 C3，区分科学否定与领域关联否定。
- [x] R4：冷/热缓存及新抓取/历史读取/输出回放完成，检查副作用。
- [x] R5：独立自审和新增相邻边界测试完成，发现的问题已修复并复测。
- [x] R6：最终 gate、验收矩阵、文档和工作区审计通过后归档。

## 计划中的工作

1. 先保护并记录现状，使用复核反例建立失败证据。
2. 先修正文覆盖，再统一领域证据和否定关系，逐步跑定向测试。
3. 用冷缓存、错误旧缓存、合法热缓存、失败恢复验证完整业务链。
4. 完成实现后重新以审核者角度看最终差异，补最可能遗漏的边界。
5. 最后一次代码修改后运行适用检查，填入证据并判断是否可完成。
6. 所有必需项满足才勾选 R6、移动计划并同步治理状态。

## 具体步骤

### R0：基线保护与可复现红测

1. 保存 `git status --short`、当前 tracked diff；对本轮候选文件及重要配置记录哈希。工作区已有大量未提交和未跟踪改动，`git diff HEAD` 不是本轮独有差异；新建文件也必须纳入基线。禁止 reset/clean/stash 覆盖用户成果。
2. 将运行证据放 `tmp/scope_coverage_round2/`，持久验收摘要写入 user guide，不能只引用易失临时文件。
3. pytest 使用 `tmp_path`；业务回放使用复制必要配置的临时项目，排除 `config/local.paths.json`。显式隔离 output/data/log/state，检查实际解析结果，而非假定环境变量已生效。沿用并验证 `tests/conftest.py` 和 Golden 的输出隔离。
4. 记录基线全量测试；先补 C1–C3 预期正确行为的测试，在当前实现上确认失败原因是目标 bug，不是 import/配置/样例构造失败。不要先改实现再声称“红测”。

**C1 最小输入：**

```python
block = (
    'Smith (2020) reported stable densities. In contrast, our new satellite '
    'measurements show thermospheric density increased by 30%. We compare '
    'these results with https://doi.org/10.1029/2020JA028000'
)
text = 'Results\n' + '\n'.join(block.replace('30%', f'{i + 20}%') for i in range(30))
```

此为合成边界样例，DOI 仅作为文本，不联网获取，不称为真实论文结论。当前 `reference_material(block)` 返回 True。复核使用 `tests.test_analysis_capacity.fake_engine(tmp_path)`（4096 context / 256 output），执行：

```python
from sciencemonitor.analysis_capacity import prepare_source, complete_manifest
from tests.test_analysis_capacity import fake_engine
engine, calls = fake_engine(tmp_path)
prepared, manifest = prepare_source(
    engine, text, 'review-synthetic', 'article', lambda value: value, {'schema': {}}
)
finished = complete_manifest(engine, manifest)
```

当前错误结果：source=5887 字符；scientific_evidence=596、references_only=5291；只有 1 次块模型调用；所有块 section 仍为 Results，却最终 complete。修复后不要求固定分块数或耗时：要求 Results 科学区间不豁免、科学块有有效证据，空证据时有界失败且不可 complete。使用可控模型保证抽取事实后可成功，不允许靠所有输入一律失败“通过”修复。

**C2 两组正例：**

| title | abstract |
| --- | --- |
| Energy-dependent transport of solar energetic particles | We investigate the acceleration and transport of solar energetic particles using spacecraft observations. |
| Magnetic reconnection in the magnetotail plasma sheet | We investigate magnetic reconnection in the magnetotail plasma sheet using in situ observations. |

**C3 正例：** title=`Storm-time density response`；abstract=`We find that thermospheric density does not increase during this storm.`

C2/C3 复现方式：读取真实 `config/sources.json` 中 `jgr_space_physics` 和 `config/topics.json`；创建包含标题、摘要、日期和合成标识的 `Paper`；调用 `TopicClassifier.classify` 及 `ScienceMonitor._collect_kept_papers_from_source(..., hydrate=False)`。可复用 `tests/test_weekly_bugfix_followup.py::scope_setup` 的构造方式。当前三条均 scope=uncertain、kept=False；C3 已有 strong_domain_anchor=True 仍被排除。新抓取应保留，历史 `_row_in_monitor_scope` 应为 True。

### R1：C1——正文区段身份不能在切块或缓存路径丢失

1. 画清调用链：`source_sections → split_source → _prepare_chunks → _request_selections/_valid_evidence/_valid_cached_evidence → _reduce_evidence → complete_manifest → llm 文章/深读缓存与笔记`。查遍所有 `_reference_material` 使用点；仅修改切块记录的 material_type 不够，当前规划、空 facts 和缓存还会按裸文本重算。
2. 定义统一的区段证据契约：区段类型、原始偏移、来源文本哈希、判定原因和必要的规则版本。明确 Results/Discussion/Conclusions 等科学区段的子块不能因为开头作者年份、结尾 DOI 被降级为参考材料。
3. 纯参考文献豁免须有可信章节/结构支持，且覆盖整个材料。标题本身不是充分条件，References 下夹有科学正文仍要保守处理。无标题列表可在结构足够强时识别；模糊作者年份叙述应归 scientific_or_unknown。不要只增加 `our`、`measurements` 等几个黑名单词。
4. 长参考列表跨块、半条引用续行可以继承已确认的参考区段证据；不确定区段不得获得这种继承。区间无缺口无重叠、中文/英文和小数边界不破坏科学限定。
5. 将相同判定传到规划、请求、空结果校验、缓存和完成状态，保持科学/参考/失败覆盖分别计数。科学块无有效证据最多既定一次修复，再失败保留可恢复 manifest，不得生成成功覆盖或覆盖旧可用笔记。
6. 重新审视 `capacity-v4-section-coverage` 等键及上层成功缓存：选择性失效受到错误参考判定影响的旧块/manifest/文章/深读缓存；无关有效缓存保留。不仅测试新键冷跑，还要主动投放旧错误 reference_only 和旧成功 coverage，验证不会被直接复用。若无法从旧记录证明安全，明确保守失效范围及成本。

验收测试至少包含：原 C1 多块 Results；Discussion/Conclusions；无标题作者年份叙述；References 内混合结果；真正纯列表（有/无标题、跨块）；标题大小写/编号/续行；原始 B3 三 DOI 混合材料；空事实失败；合法恢复与错误旧缓存；文章和深读上层缓存路径。改变分块预算后仍保持相同安全结论。

### R2：C2——领域准入覆盖实际学科，而非偶然词表

1. 对照 `config/topics.json`、`PROJECT_CONFIG.md` 的范围段、现有 anchor 与 DOMAIN，列出强领域词/组合、歧义词、辅助词及来源。优先复用或抽取共享证据层，避免 scope 与主题层继续各维护一套不一致定义。
2. 补齐明确对象及变体，例如 solar energetic particle(s)、magnetotail；审核太阳/日球层、磁层、波粒相互作用、高能粒子、电离层、热层、耦合、行星空间环境等已配置方向。每方向至少一个真实语义的合成正例；含混术语用对象组合确认，不能把 operational/prediction/裸 scintillation 或全部 keywords 无条件作为强锚点。
3. 保持 source mode 的排序/阈值语义。相同输入下各入口必须使用同一领域决策；full 不再误杀上述正例，topic_filter/watchlist 在满足各自合法阈值时正确保留，不能为了测试把所有来源策略取消。
4. 缺摘要可补取复判；明确新证据出现后先前 uncertain 可恢复。新规则在历史读取实时生效，不依赖数据库旧 topics/notes 中的旧 scope 结论；不删除历史数据。
5. 更新规则版本和可见原因，确保后续能解释为何成员变化。若引入配置化领域证据，明确唯一 source of truth 并同步相关文档，不新增互相竞争的配置入口。

验收测试至少包含：C2 两组原例、大小写/单复数/合理连字符变体；跨主题正例；只有弱词的 lunar mineralogy/相机实验负例；原 B2 完整反例；有/无摘要及补摘要后变化；新抓取与历史总结/周报/missing-source 一致；手动相关 AI 深读范围不受影响。

### R3：C3——否定的对象是科学命题还是领域关联

1. 删除“出现任一否定/背景词就丢弃整个句子”的假设。科学否定、缺少某种观测条件、与前人成果比较仍可有明确研究对象。判断应以对象和应用关系为主，必要时限制到局部子句；不引入全篇简单否定词计数。
2. 同时保护反例：只说“与电离层无关”、把空间术语当背景的矿物学/实验室光学研究，不能因删除 NEGATIVE 筛选而放行。对明确非空间研究对象和应用桥接使用一致的否定处理，避免标题未经同样判断成为绕过入口。
3. 对比测试须覆盖科学结果否定与关系否定的最小成对输入，以及中英文、标题/摘要、多句、同句转折、without/background/previous/unaffected。对于无法可靠判定的例子写出保守策略与原因；不能用 uncertain 掩盖本计划明确正例。

建议固定案例：C3 原例应保留；`We study thermospheric density without assuming hydrostatic equilibrium.` 应保留；`Unlike previous models, we measure thermospheric density directly.` 应保留。以 lunar mineralogy 为对象且仅说明 `This work is unrelated to ionospheric disturbances.` 的论文不应保留；但使用脉冲星观测地球电离层、月球任务引发电离层扰动的真实桥接正例仍保留。测试预期须先按研究对象解释，不跟随当前实现输出反写。

### R4：业务回放、缓存恢复与输出副作用

1. 建立可控输入的小型隔离项目：C2/C3 正例、原 B2 负例、正常空间物理论文、C1 长正文和纯参考段。使用当前配置与确定性替身 provider 走真实 pipeline/渲染/重载入口，禁止 mock 掉被测 scope、分块或完成判定。
2. 分别检查首次运行、合法热缓存、投放错误旧缓存、某科学块失败、恢复运行。核对模型调用的块区间、manifest 分类/总长度、最终笔记覆盖标记和周报成员；合法热缓存复用，错误缓存重做，恢复仅重做必要部分。
3. 失败后旧笔记不被错误成功产物覆盖，历史记录保留；计数、missing-source 和实际队列一致。回归前序完整摘录与 ETA，用既有测试验证不因新增分析块或缓存失效残留工作量。
4. 用已有本地真实案例源材料做一次离线切块/分类回放，人工看正文与参考段边界、标题清洗和末段结果是否仍在；没有本地材料时可通过已有 fixture/测试资产验证可得链路，明确材料覆盖限制。确定性问题不依赖付费或长时间真实模型才能关闭；如另跑真实模型，单独记录 provider/model、输入和人工核对结果，不能混同替身回放。
5. 与 R0 对比源码配置、pending/formal 标签资产、预算和输出隔离证据。CLI 可能同步配置或标签文档，注意并发用户改动，不可盲目用旧副本覆盖。前序曾有 3 张私人词云被测试覆盖，详见旧验收记录；本轮不得复发，也不顺手重建这些历史资产。

### R5：独立自审与修复闭环

完成实现后，先不勾选 R6。以审核者身份重新读取“相对 R0 的最终改动”和入口调用链，单独产出 review 记录，至少回答：

1. 是否还有绕过统一判定的 cache/empty facts/direct/manual/恢复入口？更换分块大小或删除标题是否产生错误成功？
2. 是否只把本次样例词加进正则，导致同义表达、新主题或正常否定结果继续漏报？是否因此放进弱词负例？
3. 章节/领域判定是否在清洗前后、标题与摘要、历史与新增路径不一致？
4. 测试是否真正跨过业务过滤与最终完成状态，是否 mock 掉关键逻辑？覆盖 complete 是否仅表示区间处理完成而被文案夸大为所有科学事实正确？
5. 是否意外改变研究偏好、输出目录、标签、预算，或吞掉失败而宣称成功？

此阶段在初始回归矩阵之外，为 C1/C2/C3 各补至少一个有理由的相邻边界，或记录已有测试如何确实覆盖所想到的边界。发现实质问题就继续修复并重跑受影响检查；不能用“另开计划”绕过本轮验收所必需的修复。没有发现则明确说明审查范围和限制，不编造 finding。

### R6：最终验收、结果记录与归档

1. 最后一次相关代码变更后执行下方验证，记录命令、环境隔离、退出码、数量和关键输出；不得拿修改前或前序任务日志充当本轮通过。
2. 填下方验收矩阵，保存关键失败前/修复后证据到新的验收文档。为 C1 记录科学/参考字符分布和完成状态，为 C2/C3 记录标题、预期、实际领域决定、来源模式与队列结果。
3. 判断所有必需项是否通过且无未解决的本轮 High/Medium correctness 问题。若环境阻塞或必要测试未跑，保留 active、未勾选项和准确原因，最终回复“尚未完成”；不能把“预计通过”写成通过。
4. 满足条件后补 `结果与复盘`，勾选全部阶段，将本文件移至 completed，同步 GovernanceBoard 和文档链接。归档后复查计划/文档结构、链接与 diff；若仅归档文档变动无需重复全量模型回放。
5. 最终回复报告修复了什么、验证了什么、残留限制和验收文件位置。完成本任务不等于发布版本。

## 发现与意外

- 起草时已确认：已有 525 项绿测仍未覆盖 C1 的 Results 多块继承问题、C2 的明确领域词缺口和 C3 的否定结果误杀。
- 当前 C1 的裸文本判定在切块、操作规划、空 facts 及缓存多个位置重复调用；仅修 `source_sections` 展示字段存在漏修风险。
- R0：基线 status、tracked.diff、343 个文件哈希及压缩快照在 `tmp/scope_coverage_round2/baseline/`。首次把快照 Python 源文件展开到 tmp 导致 pytest 重复收集；随后压缩并移走展开目录，重跑确认 **525 passed + 4 个新增目标红测失败**（28.12s），不是业务错误。红测单独运行 4 failed。
- R1：裸文本参考判定在子块复算导致身份丢失；现按完整区段的结构证据继承，含偏移、哈希、版本、原因。长纯参考列表无需编造事实即可分层归并；清洗不能单凭 References 标题删除混合正文。
- R2：移除 topics 独立强/弱锚点词表，使用 scope 决策作为准入锚点，保留主题、噪声和来源模式条件。加入明确空间对象及连字符/复数变体。C2 修复后仅 C3 红测仍失败（1 failed, 9 passed）。
- R3：只否定领域关系，不否定科学谓词；标题摘要共用局部规则，非空间对象与实际应用桥接同时校验。
- R4 初步：92 项新增测试通过；真实 pipeline 离线替身回放完成抓取过滤、历史保留、三篇笔记与周报、块失败保留旧笔记、只重做失败块和最终合成。测试构造曾误把 missing-source 当成所有待总结记录，已按无摘要业务语义修正。

- R5：相邻红测 3 failed（旧笔记绕过、小数点分句、关系否定的非空间对象），修复后通过；继续发现失败回退会刷新旧笔记时间戳，已禁止回退修复写出并做字节级测试。坏 current coverage、source_hash、missing-source 真实条件继续补测。
- 熵检查曾超出总预算及函数预算；通过合并重复分支/清洗扫描和移除多余局部变量解决，没有放宽预算。代码全量初次回归 617 passed，最终实现仍需重跑。

## 决策记录

- 2026-11-19：单独建立第二轮计划，以 C1–C3 跟踪，保留前序完成记录但撤销“当前已无阻塞”的推断。
- 2026-11-19：先用确定性反例验证 correctness；真实模型抽样用于补充语义检查，不替代区段/准入规则测试。
- 2026-11-19：修复同时检查漏报与误报，禁止用全放行或全失败来满足单侧断言。
- `source_sections.py` 持有唯一参考豁免判定；科学章节永不豁免，未知格式保守分析，已证明的完整参考区段可向续行子块传递证据。
- capacity-v5 使旧 chunked 上层成功失效；保留 v4 缓存命名空间，用当前区段身份逐块重新验证旧证据，合法原文片段复用、错误空参考重做。direct、人工与 Codex 既有缓存策略保留。
- `monitor_scope.py` 为领域证据的代码 source of truth，config/topics.json 仍只负责主题分类，不把其弱词作为领域准入。

## 结果与复盘

当前状态：**R0–R6 已完成；C1–C3 与自审相邻问题关闭，必需验收通过，按规则归档。**

完整行为、红测、自审闭环与副作用记录见 [本轮验收](../../user_guides/scope_coverage_round2_validation.md)。真实模型冷跑失败与确定性重放/合法热缓存验收分别记录，未刷新 fixture 或宣称冷模型通过。

| 验收项 | 必须满足的条件 | 状态 / 证据 |
| --- | --- | --- |
| C1 多块正文 | Results 等科学块不被豁免；空证据有界失败；有效证据可正常完成 | 通过：5887/5887 科学字符、参考 0、10 块，空证据有界失败；final_acceptance.json 与 112 项新增回归。 |
| C1 参考与缓存 | 纯参考可处理；混合/未知保守；旧错误成功不能绕过；合法缓存/恢复有效 | 通过：跨块参考继承、混合保守、旧块及文章/深读/笔记缓存重验、单块恢复；定向 230 passed。 |
| C2 正负例 | 明确空间物理方向保留，弱词/非空间对象不自动放行 | 通过：跨主题/三模式/变体、弱词负例、补摘要恢复；原 C2 两例及历史均保留。 |
| C3 成对语义 | 否定科学结果保留；否定领域关系不被当作桥接 | 通过：否定科学结论/缺条件/比较保留；关系否定与背景不桥接；含中英文过程独立性补测。 |
| 业务一致性 | 新抓取、历史总结、周报统计、missing-source 与实际队列一致 | 通过：隔离新抓取 4→3、历史保留 4、周报 3；missing-source、失败旧笔记字节、恢复队列均验证。 |
| 原修复回归 | 前序 B1–B4 和相关全链路测试通过，手动深读范围保留 | 通过：前序 B1–B4 定向及全量 637 passed，AI 深读上层缓存测试保持独立准入。 |
| 自审 | C1–C3 相邻边界、自审问题和修复结果有记录，无未关闭阻塞 | 通过：旧笔记绕过、小数分句、非空间对象关系、失败时间戳和过程独立性均补红测/修复，零未关闭核心问题。 |
| 最终检查 | 适用测试/gate 在最终实现上通过，未跑项不冒充通过 | 通过：default 含最终 pytest 637、Golden 3/3；doctor/entropy/audit/output 均 exit 0；真实 fixture 原命令合法热缓存 4/4（冷模型额外尝试未通过，保留记录）。 |
| 副作用及交付 | 未侵入私人输出/无关改动；验收文档、计划、看板一致 | 通过：配置/标签/预算/fixtures 与 R0 同；最终验收前后私人输出 3747 文件哈希同；文档、看板、计划归档同步。 |

## 验证

在 R0 确认隔离路径后运行。以下为命令清单，不表示已经执行。CLI 初始化可能同步项目配置，必须对照 R0 检查；业务写出测试应在隔离副本或临时项目内运行。

```bash
./.venv/bin/python -m pytest -q tests/test_scope_coverage_round2.py tests/test_analysis_capacity.py tests/test_weekly_bugfix_followup.py tests/test_weekly_reliability.py tests/test_weekly_integration.py tests/test_pipeline.py tests/test_report_evidence.py tests/test_run_events.py
./.venv/bin/python -m pytest -q
./scripts/run_science_monitor.sh doctor --consistency-only
./scripts/run_science_monitor.sh golden-eval
./scripts/run_science_monitor.sh real-eval --check-fixtures
./scripts/run_science_monitor.sh entropy-check
./scripts/run_science_monitor.sh harness-audit --no-write-report
./scripts/run_science_monitor.sh harness-check --profile default
git diff --check
```

补充要求：

- default gate 若已在同一最终源码状态完整执行 pytest/Golden，可引用其详细结果避免无意义重复，但必须确认未跳过。
- 如果修改 UI/进度显示，再跑相关 config_ui 测试和 `harness-check --profile ui`；如果改标签/输出格式，在隔离的**非空**输出样例库跑 `--profile output`，`empty` 不算输出验收成功。
- fixture 不一致先解释差异，不为绿测直接接受新输出；只有科学内容和结构经检查确认的修正才更新基线并记录原因。
- 按需运行新增模块对应定向测试。失败先定位环境/既有缺陷/本轮回归，记录证据并修正；不得放宽预算或跳过失败项来关闭任务。

最终验收（2026-11-19）：定向 230 passed / 29 warnings / 7.67s；default 内最终全量 637 passed / 55 warnings / 31.79s，Golden 3/3，doctor/entropy/audit/default/output 通过，output 实扫 5 个业务文件；已审实际响应离线重放及原始 CLI 合法热缓存 fixture 均 4/4。额外空缓存实际 Ollama 尝试发生输出漂移/非法 ID，未接受或更新 fixture，相关限制完整保留。末次规则修改后全部适用代码检查已重跑；随后仅文档归档，另复查结构/链接/diff。
