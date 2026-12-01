# 计划：2026-11-20_真实论文漏收修订

## 目的 / 大图景

仅修复真实论文原始输入已经证明的两类漏收，不再以自编句子或拼接背景作为改动依据。此计划替代 `2026-11-19_scope_regression_and_acceptance_contract.md`；前计划撤回，不算执行完成。执行模型可直接按本文件逐步工作。

用户最新要求：使用真实案例测试，确认确有修改需要后才写入优化计划。本轮已查项目数据库、在线核对 Crossref，并用实际筛选入口重放；以下 R1/R2 有实证。此句记录计划建立时状态；现已按以下进度完成修复。

## 背景与定位

仓库根目录 `<project>`。执行前遵循 AGENTS 启动阅读顺序，补读 `docs/workflow_specs/source_of_truth_matrix.md`。详细复核见 `docs/user_guides/real_case_review_2026_11_20.md`。

检查数据库全部 **439 条原始记录**，420 条有摘要；当前 scope 为 include 412、uncertain 16、exclude 11。实际来源模式下新抓取筛选保留 411 条。27 条 non-include 并非全部误判，不能把这一数目报告成漏收数或错误率。

以下四篇在线 Crossref 标题与本地记录完全相同；Crossref 摘要经项目原有 `clean_abstract_text` 后与数据库逐字相同。没有改写、翻译、增删科学内容，也没有编造 DOI。

| 编号 | 真实论文 / DOI | 原始摘要中的研究对象 | 当前结果及确认影响 |
| --- | --- | --- | --- |
| R1a | Propagation Velocities and Growth Rates of Short Large‐Amplitude Magnetic Structures (SLAMS) in the Foreshock of Earth；`10.1029/2025JA034871` | Cluster 观测地球前震区的 258 个 SLAMS、弓激波 | full 来源，scope=uncertain，新抓取及历史读取均不保留 |
| R1b | Investigation of Causal Relationships of the Cross‐Scale Wave Coupling Through Information Theoretical Approach；`10.1029/2025JA034436` | MMS 在高纬 cusp 的电子微注入、离子回旋波与镜模 | full 来源，scope=uncertain，新抓取及历史读取均不保留 |
| R1c | Multistep Electron Acceleration in Multiple Dynamic Electron‐Scale Current Sheets；`10.1029/2025JA034891` | MMS、等离子体片、BBF、电子尺度电流片及加速 | full 来源，scope=uncertain，新抓取及历史读取均不保留 |
| R2 | Chang’E-6 reveals solar wind–dependent H− ions on the Moon；`10.1126/sciadv.adw1162` | NILS 观测负氢离子、太阳风—表面相互作用和月球等离子体环境 | watchlist 来源，scope=exclude，证据仅 lunar surface；新抓取及历史读取均不保留 |

表格为可读性将 R2 标题的 HTML 上标显示为 H−；测试输入必须保留冻结的原始 title/abstract，经过项目既有清洗流程。R1 属于此前仍存在的识别缺口；R2 与第二轮前快照对比是 include→exclude，属于已证实的真实回归。

严重程度：两类均按 **Medium（实际漏收，无数据库删除）** 跟踪；不把未检查的全部文献或未知性能风险升级为阻塞。

## 工作范围

- `src/sciencemonitor/monitor_scope.py` 的领域对象识别与排除规则；必要时调整 `topics.py` / `pipeline.py` 的一致性，不先做全局角色解析重构。
- 冻结上述真实标题/摘要及对照论文，新增真实范围回归测试。可用 `tests/fixtures/real_monitor_scope_cases.json`、`tests/test_real_monitor_scope.py`，其中每条都有 DOI、来源 URL、获取时间和预期依据。
- 本计划、治理看板及验收记录；行为契约改变时同步相关 workflow spec。只有实际改变 source of truth/架构时才扩大文档更新范围。

## 非目标

- 撤回此前仅由合成输入支持的 D1/D2 强制修复、通用角色模型、中文关系重构、受控拼接/变异测试要求。此次 439 条真实输入没有中文标题或摘要，未证实 D2 的真实影响。
- 两篇真实论文的当前模型空分析缓存测试均成功，故不把短 ID、动态 enum、Ollama schema 接入等 L1 改造列为本轮必改；保留历史失败记录，但不据此强行扩大范围。
- 不修改用户研究偏好，不把所有 full 或 uncertain 放行，不把所有含 solar wind 的矿物学论文保留。
- 不删除历史数据库记录、笔记或全部缓存，不向私人输出库写测试文件，不改预算来过 gate，不发布或推送。
- 不因为采用真实案例而删除既有测试；本轮新增验收证据使用真实输入。

## 进度

- [x] S0：冻结真实输入与基线，四篇漏收红测成立。
- [x] S1：修复 R1 的明确领域对象/任务与物理语境识别。
- [x] S2：修复 R2 的月球等离子体误排除，并保留真实地质负例过滤。
- [x] S3：按真实来源模式回放全部 439 条，逐项解释成员变化。
- [x] S4：最终自审、适用检查与真实案例验收通过后归档。

## 计划中的工作

1. 保留原始元数据和获取证据，先复现四篇真实论文失败。
2. 最小充分地补领域识别，再修月球表面位置被当成非空间对象的问题。
3. 用真实负例检查误收，用原本保留的真实论文检查回归。
4. 比较全数据库新旧成员，并走实际业务入口。
5. 所有必需检查通过且无未解释成员变化后，才声明本计划完成。

## 具体步骤

### S0：真实输入冻结与红测

先记录当前 tracked/untracked 基线及候选文件哈希；工作区已有大量前序成果，禁止 reset/clean。证据目录现为 `tmp/real_case_review_20261119/`（采集于 11 月 19 日，报告于 11 月 20 日整理）：

- `database_scope_audit.json`：439 条完整原始 row、scope、实际来源模式、新抓取/历史保留结果。
- `crossref_verified.json`：四篇在线核验的原始标题/JATS 摘要、来源 URL、获取时间。
- `verified_comparison.json`：与数据库逐字比较及新抓 Crossref 输入的判定结果。
- `review_real.py`：只读数据库、原始输入筛选和真实模型抽样脚本；`--cold` 会调用模型，默认不需要为本次筛选修复重复运行。

将所需真实记录复制为版本化 fixture；若 tmp 已不存在，通过 DOI 的 Crossref 单篇接口重新获取并记录版本差异，不凭记忆重写摘要。测试中只允许调用项目正常清洗，不能手动塞入 thermosphere/magnetosphere 等词使其通过。

新建四篇原输入测试，使用真实 `config/sources.json` 的来源与 mode：R1 三篇为 jgr_space_physics/full，R2 为 science_advances/watchlist。断言 scope 应 include；`TopicClassifier` 和 `_collect_kept_papers_from_source(..., hydrate=False)` 应保留；历史 `_row_in_monitor_scope` 应为 True。先确认当前失败由判定导致，再修改代码。

### S1：R1 明确领域证据

定位 `monitor_scope.py::DOMAIN`、`topics.py` 锚点与 pipeline 的 include 强制条件。三篇材料都有充分空间物理研究内容，不是缺摘要，不应继续停留在 awaiting_abstract 或无领域证据。

优先采取小范围规则调整：地球前震区/弓激波等明确对象可作为强证据；MMS/Cluster 等任务名应结合 spacecraft、cusp、plasma sheet、观测波模等真实上下文，避免裸缩写匹配。具体词及组合从这几篇原始材料和现有配置提取，不按 DOI/title 全句硬编码白名单。

避免把通用 plasma、simulation、wave 或所有主题关键词无条件升为领域证据。是否必须引入新结构由实际代码复杂度决定；不因前一版方案写过角色模型就照搬。

验收：三篇原文无需更改均进入新抓取和历史分析；来源策略、既有无关论文过滤保持有效。

### S2：R2 月球表面是位置，不能独立证明矿物学

当前 SUBJECTS 包含 `lunar surface`，且它优先否决 solar wind 等正证据；BRIDGE 又集中在地球电离层等应用，所以嫦娥六号真实等离子体论文被排除。

修订该冲突的最小规则：不要将 lunar surface 单独视作非空间研究对象；结合真实研究产物区分负离子/等离子体环境与月壤矿物、形貌及空间风化。不能仅用“同时出现 solar wind 就放行”，因为真实负例也有太阳风照射。

必须使用以下已有真实对照，并保留原始全文标题/摘要：

| DOI | 对照用途 |
| --- | --- |
| `10.1029/2025GL118718` | Coupled Space Weathering: Nanophase Iron Formation by Micrometeoroid Impact and Solar Wind Sputtering；含太阳风但研究月壤风化/铁形成，按现有范围继续排除 |
| `10.5194/angeo-44-1331-2026` | JANUS 对 Langrenus 撞击坑及月海间高地的形貌/光谱研究，继续排除 |
| `10.3847/1538-4357/aeb6a9` | FRB 光谱 H I 吸收及 scintillation，继续排除 |
| `10.1126/science.aeh5267` | 地核铁的熔化/电阻率，虽含 Joule heating，仍继续排除 |

验收：嫦娥六号原始输入在原 watchlist 策略下保留；上述对照不因修复获得误放行。不得通过改来源模式/分数阈值或改变用户范围完成测试。

### S3：全量真实记录与业务入口回放

使用冻结的 439 条逐条比较旧新结果，列出 DOI、标题、原决定、新决定、证据和理由。最低预期是四个已确认正例恢复；不得把“多收就是好”当准则。其他成员改变逐条核对真实摘要；模糊学科边界列为待判断，不强制认定错误。

使用真实来源模式；不把换 mode、添句子、同义改写或翻译所得数据称为真实案例。原已 include 的热层论文如 `10.1029/2025GL117874`、`10.1029/2025GL119835`、`10.1029/2025GL120471` 应保持保留。

在隔离项目测试从真实 row 进入新抓取、历史总结、周报成员统计和 missing-source 的一致性。网络可以使用保存的真实响应，模型可以复用已认可的真实缓存，但必须说明重放/缓存边界，不能拿模型替身输出冒充真实生成。筛选检查无需为 439 篇调用大模型；不要生成私人库笔记。

查看未知/被过滤的其他真实记录只用于发现候选，不自动扩成修复清单。若确有新增问题，先保存 DOI、原始材料、实际失败和影响，再更新本计划。

### S4：自审、检查及完成判定

重新看最终差异：是否对 DOI 或全文标题做特判；是否放宽到所有 full/所有太阳风材料；是否有其他业务入口继续用旧规则；是否改动了研究偏好/配置/标签/预算。新规则增加范围时同步规则版本及文档说明。

完成条件：四篇确认正例保留，四篇负例继续过滤，真实成员变化无未解释退化，新抓取/历史/周报队列一致，必需检查通过，副作用可控。测试失败先修复，不通过刷新期望掩盖。必要验证未跑则明确未完成，计划留 active。

最终验收只报告实际证据，不宣称所有未来论文无错误。完成后填结果/验证，勾选全部步骤、移到 completed，并更新治理看板。

## 发现与意外

- 首次 default 在父进程设置 STATE_ROOT 后，test_runner 仅清除 OUTPUT/DATA/LOG，残留 STATE 导致测试共享缓存/数据库，23 failed、625 passed。属于本轮验证环境错误；重跑不传 STATE，保留隔离 OUTPUT/DATA/LOG。没有据此改测试期望或业务代码。首次 entropy 超总行数 4 行，合并新对象到既有 DOMAIN 声明及上下文证据汇集，预算不变。

- 执行中保存 `tmp/real_scope_fix_20261120/baseline_hashes.json` 与 status；版本化 fixture 冻结全部 439 条原始 row、旧决定/来源模式及四篇 Crossref 原始响应（含 URL/获取时间），未改写 title/abstract。
- S0 红测：四篇正例分别 3 uncertain / 1 exclude，4 failed、4 passed；修复后初步定向 191 passed，补齐全库/业务入口后 194 passed。
- S3 实际回放仅五篇成员变化：四篇已确认正例，另有 `10.1029/2026ja035653`（Cassini 土星射电发射）因 plasma sheet 从 uncertain 恢复。其原始摘要明确用等离子体片变薄解释 PPO 相位组织，符合空间物理范围；保留该额外恢复，无需 DOI 特判。全库新 scope=417 include/12 uncertain/10 exclude，新抓取 416、历史准入 417，其余 434 条决定/成员不变。
- 初次全库测试错误地用 DOI 字典遍历，6 条无 DOI 记录折叠为一条，得到 434；改为逐条遍历 439 条并以 fingerprint 核对 missing-source。原始 fixture 与业务逻辑未为此变动。
- 隔离业务回放：12 篇真实记录（恢复 5 + 热层对照 3 + 负例 4），新抓取保留 8；加入历史负例后仍存 12，历史总结队列/实际周报统计均 8。测试在分析队列边界记录 skip，不生成科学文本，不调用模型；全 439 条另验 missing-source 原始空摘要队列。

- 原“热层+黑洞”和中文肯定句是合成输入，已从本轮优化范围撤回；本次无中文原始记录，不能用它证明实际漏收。
- 真实嫦娥六号论文提供了独立的新证据，证明当前排除规则误伤月球等离子体研究，不需要先前牵强例子。
- 两篇真实案例当前空分析缓存运行成功：漠河 23887 字符/50.90 秒；ResNet 43460 字符/68.32 秒；共 10 次真实模型请求成功、无 rejected payload。它们不证明未来永不失败，也不支持当前强制重构模型选择机制。
- 数据库已是历史入库集合，不含此前所有抓取后被拒绝的论文；本次不能计算整个期刊流的召回率。

## 决策记录

- 2026-11-20 执行：规则升为 scope-v5-real-space-objects；补明确地球前震区、等离子体片及月球等离子体对象，MMS/Cluster 必须同分句有 cusp/波模/重联等物理语境；移除 lunar surface 单独排除。保留矿物、风化、撞击坑和其他非空间对象排除及原来源策略。
- 2026-11-20 执行：新增 Cassini 恢复有原始摘要和实际三入口结果支持，作为规则自然覆盖的已解释变化，不追加架构或模型重构。

- 2026-11-20：用户要求真实案例作为优化依据；撤回仅合成证据支持的 D1/D2 及大范围架构改造。
- 2026-11-20：仅保留两类、四篇原文证实的漏收，采用最小充分修复与真实正负对照。
- 2026-11-20：当前实际模型抽样成功；历史冷跑失败保留为历史事实，不据此自动追加必改 L1。

## 结果与复盘

当前状态：**S0–S4 已完成并归档。** 运行时仅修改 monitor_scope.py；主题/来源配置、研究偏好和模型链路未改。

| 验收项 | 修复前事实 | 修复后证据 |
| --- | --- | --- |
| R1 三篇明确空间物理研究 | 原始输入均 uncertain，新抓取/历史均过滤 | 三篇 include，新抓取/历史均保留 |
| R2 嫦娥六号 | lunar surface 导致 exclude，原 watchlist 过滤 | 原 watchlist 策略下 include/保留 |
| 四篇真实负例 | 当前均过滤 | 四篇仍 exclude，新抓取/历史均过滤 |
| 全 439 条真实记录差异 | 基线已保存，412 include/16 uncertain/11 exclude | 417/12/10；仅五篇恢复，含已核对 Cassini，零退化 |
| 业务入口一致性 | 四篇均确认受影响，无数据库删除 | 12 篇隔离业务回放，8 篇队列/周报统计一致，历史负例不删除；439 条 missing-source 一致 |
| 适用测试与副作用 | 不修改私人输出/研究配置 | 定向 194；最终源码 default 全量 648（57 warnings，31.24s）/ Golden 3；doctor/entropy/audit/default/diff 通过 |

验收细节见 `docs/user_guides/real_paper_scope_fix_validation.md`；相对启动基线，仅业务 monitor_scope、真实 fixture/测试和治理说明改变，配置/研究偏好/标签/预算/生成 fixture 均未变。新增 Cassini 恢复已核对；未发现未解释成员变化。保留验证环境错误/DOI 字典漏遍历/熵超预算的中间失败记录，不重复冷模型。

## 验证

在隔离输出/状态路径下执行，CLI 可能同步配置，必须对照基线检查副作用。

```bash
./.venv/bin/python -m pytest -q tests/test_real_monitor_scope.py tests/test_pipeline.py tests/test_scope_coverage_round2.py tests/test_weekly_bugfix_followup.py
./.venv/bin/python -m pytest -q
./scripts/run_science_monitor.sh doctor --consistency-only
./scripts/run_science_monitor.sh golden-eval
./scripts/run_science_monitor.sh entropy-check
./scripts/run_science_monitor.sh harness-audit --no-write-report
./scripts/run_science_monitor.sh harness-check --profile default
git diff --check
```

真实 fixture 比较按改动范围选择：如果仅修 scope、不改文章生成/模型调用，不要求为此重复冷模型抽样；若改变真实案例链路，则跑 `real-eval --check-fixtures` 并明确冷/热缓存。default 已执行同一最终源码的全量测试/Golden 时可引用明细避免重复。实际交付必须附四篇正例、四篇负例和全库成员差异的真实回放结果，不能仅交一行“pytest 全绿”。

最终源码 default：`tmp/real_scope_fix_20261120/final_source_default_gate.log`，648 passed、57 warnings、31.24s，Golden 3/3、updated=0，overall=ok。最终 replay 439 条仅五篇恢复，原始输入与采集证据逐字一致；适用检查通过后移至 completed。完整验收见 [真实修订验收记录](../../user_guides/real_paper_scope_fix_validation.md)。
