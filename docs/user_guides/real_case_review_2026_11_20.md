# 真实论文复核记录：2026-11-20

按用户要求，仅以真实论文原始输入和实际运行结果评估修改必要性。数据与模型运行在 2026-11-19 采集，本文于 2026-11-20 整理。不再用自编句子决定本轮优化范围，未修改业务源码。

## 方法与边界

- 以 SQLite `mode=ro` 读取项目 `data/science_monitor.db` 的全部 439 条论文记录，覆盖数据库日期 2026-03-08 至 2026-11-16；420 条有摘要，无中文标题/摘要。
- 原样使用数据库 title/abstract，调用当前 `monitor_scope_decision`、`TopicClassifier`、`ScienceMonitor._collect_kept_papers_from_source(..., hydrate=False)` 和 `_row_in_monitor_scope`；source mode 从当前 sources.json 读取，没有虚构来源或调换模式。
- 对四篇确认漏收的论文，直接请求 Crossref DOI 单篇记录。标题与本地完全一致；JATS 摘要经项目原有 `clean_abstract_text` 后与本地逐字一致。没有翻译或人工添加领域词。
- 两篇已有本地 PDF 来源案例，使用其未改动的完整科学文本缓存及当前实际 Ollama provider，在全新隔离分析缓存中调用 `AnalysisEngine.analyze_article`。不使用替身模型或已审响应回放，也不写正式笔记/周报。
- 这是历史已入库集合的重放，不是所有期刊来稿的随机样本；不能据此计算总体精确率或召回率。模型测试覆盖分析链路，不等于重新验证 PDF 抽取、最终 Markdown/索引以及全部科学语义。

运行证据在 `tmp/real_case_review_20261119/`：`review_real.py`、`database_scope_audit.json`、`crossref_verified.json`、`verified_comparison.json`、`live_cold_results.json`。本文保存长期可读结论；临时文件丢失时可按 DOI 重新获取真实输入，并记录版本差异。

## 全库结果

| 项目 | 数量 |
| --- | ---: |
| 数据库记录 | 439 |
| scope include | 412 |
| scope uncertain | 16 |
| scope exclude | 11 |
| 按实际来源模式的新抓取筛选保留 | 411 |
| 其中已逐篇确认的误过滤 | 至少 4 |

27 条 uncertain/exclude 中包含 Issue Information、审稿人致谢、地质、天体物理、无摘要和学科边界不明确等情况，**不能把 27 条全部称为 bug**。新抓取保留数还受来源策略和非研究标题过滤影响，因此不要求与 scope include 数完全相同。

## 确认需要修改：明确空间物理研究识别遗漏

严重程度 Medium。以下三篇均来自 `jgr_space_physics/full`，摘要充分，当前为 uncertain / no_domain_evidence_in_available_material；真实新抓取与历史读取结果均为 False。它们已经在数据库里，不是记录被删除，而是后续业务队列漏掉。

1. [Propagation Velocities and Growth Rates of Short Large‐Amplitude Magnetic Structures (SLAMS) in the Foreshock of Earth](https://doi.org/10.1029/2025JA034871)。摘要原文包含 “258 SLAMS in the foreshock of Earth using data from Cluster” 以及 bow shock。地球前震区和弓激波属于明确空间物理研究对象，现有领域识别未覆盖。
2. [Investigation of Causal Relationships of the Cross‐Scale Wave Coupling Through Information Theoretical Approach](https://doi.org/10.1029/2025JA034436)。摘要原文为 MMS spacecraft 在 high-altitude cusp 的电子微注入、ion cyclotron waves 与 mirror mode structures。以 MMS 及物理区域/波模联合识别有明确依据。
3. [Multistep Electron Acceleration in Multiple Dynamic Electron‐Scale Current Sheets](https://doi.org/10.1029/2025JA034891)。摘要原文讨论 Plasma Sheet、Bursty Bulk Flows、MMS、电子尺度电流片与电子加速。该类表述未使用现有规则要求的 magnetosphere 等词，也被遗漏。

对应在线核验来源：

- https://api.crossref.org/works/10.1029%2F2025JA034871
- https://api.crossref.org/works/10.1029%2F2025JA034436
- https://api.crossref.org/works/10.1029%2F2025JA034891

修复建议：从真实材料补充明确对象及任务/物理语境组合；不按 DOI 白名单放行，也不恢复所有 full/uncertain 无条件保留。先建立原始数据 fixture，再改最小充分规则。

## 确认需要修改：月球等离子体论文被表面位置词误排除

严重程度 Medium。[Chang’E-6 reveals solar wind–dependent H− ions on the Moon](https://doi.org/10.1126/sciadv.adw1162)，来源 `science_advances/watchlist`。

摘要原文明确说 NILS 检测负氢离子、离子谱与 solar wind parameters 正相关，并讨论 “solar wind–surface interaction” 和 “lunar plasma environment”。研究对象是带电粒子与月球等离子体环境，不是月壤矿物成分或地貌。

当前结果：scope=exclude，matched_evidence=`lunar surface`，新抓取/历史均 False。读取第二轮前的代码快照，以相同原始 title/abstract 对比，旧判定 include、当前 exclude，确认是实际论文上的回归。

在线核验：https://api.crossref.org/works/10.1126%2Fsciadv.adw1162 。原始标题保留 HTML 上标，本文仅为展示排成 H−；测试不能用本文重写标题替代原输入。

修复建议：lunar surface 是位置，不能单独作为非空间研究对象否决；根据真实研究内容区分等离子体环境和矿物/地质研究。必须保留以下真实负例过滤，尤其不能简单让所有 solar wind 材料通过：

| 原始 DOI | 当前结果 | 保留过滤的依据 |
| --- | --- | --- |
| `10.1029/2025GL118718` | exclude，新抓取/历史 False | 月壤空间风化和纳米铁形成，虽含太阳风 |
| `10.5194/angeo-44-1331-2026` | exclude，新抓取/历史 False | JANUS 撞击坑形貌与矿物光谱 |
| `10.3847/1538-4357/aeb6a9` | exclude，新抓取/历史 False | FRB 光谱中的 H I 吸收/闪烁 |
| `10.1126/science.aeh5267` | exclude，新抓取/历史 False | 地核条件下铁熔化与电阻率，虽含 Joule heating |

以上对照来自数据库原始采集记录；本次没有逐条重新在线抓取负例，因此不称它们已全部通过此次在线元数据核验。

## 实际模型空分析缓存抽样

模型：`ollama_api / qwen3.8:27b-mxfp8`，当前配置 context=32768、output reserve=4096。仅复制项目配置且排除 local.paths.json；数据、日志、输出均定位到隔离目录。每篇分析缓存和块缓存均为空；使用原有本地 PDF 提取来源缓存，不重取远端全文。

| 真实论文 | 输入字符 | 源块数 | 结果 | 耗时 |
| --- | ---: | ---: | --- | ---: |
| [漠河 2025 元旦磁暴热层风](https://doi.org/10.1029/2025JA034386) | 23887 | 3 | complete；科学覆盖 23887，失败/参考 0 | 50.90 s |
| [ResNet 提取热层质量密度变化](https://doi.org/10.1029/2022SW003376) | 43460 | 5 | complete；科学覆盖 43460，失败/参考 0 | 68.32 s |

共 10 次模型请求：8 次块选择、2 次文章合成，全部 success；无选择修复请求、无 rejected payload，所有块 cache_hit=False。批任务结束检查 Ollama 驻留模型为空。第二篇复用了任务内模型驻留，因此这里的“冷”指空分析缓存，不指每篇都重新加载模型。

来源哈希：

- 漠河：`4924f2b6953f460d54e51cb5e15435d1c1a019bbaaa42e8acd33535687deebae`。
- ResNet：`3e051e1f2c9820bc9c9001b01c4702b6c4a11f1fcd1a533d0ed889ed27ff92bf`。

两份结果已读取检查：漠河总结保留观测风速与模拟背景的区别，并明确观测局限；ResNet 总结包含 CHAMP、ResNet/MLP、AE/SYM-H 及数据范围。本次没有做逐句外部专家审定，因此 complete 只表示分析覆盖契约成功，不代表所有科学措辞已获绝对保证。

前序有真实非法 ID 失败记录，本次抽样未复现。结论是**本次两篇成功，不将模型选择重构列为本轮必改**；不是宣布历史失败不存在，也不是用两次成功估计长期成功率。

## 对原优化方案的处置

- 撤回仅由热层/黑洞拼接例支持的 D1 强制修改；无需证明这种输入应该 include。
- 撤回仅由自编中文句支持的 D2 本轮修改要求。本次真实采集记录无中文标题/摘要，不能据此评估中文问题实际影响。
- 移除通用对象角色重构、合成变换/受控破坏和模型 ID 重构等预设实施要求；是否需要结构调整由真实修复复杂度决定。
- 只保留以上两类、四篇已核验漏收；旧草案撤回快照在运行证据目录，未以“修复完成”归档。
- 新执行计划：[真实论文漏收修订](../exec_plans/completed/2026-11-20_real_paper_scope_fix.md)。本记录建立时只完成复核和计划；后续执行已归档，见下文补记。

本轮不重复跑完整合成测试套件来冒充真实案例评估；此前 637 项通过属于前次代码回归记录。本次提交前仅对文档/ExecPlan 结构、链接和 diff 做相应检查。

## 后续执行补记

2026-11-20 已完成 R1/R2 修复，见 [真实修订验收记录](real_paper_scope_fix_validation.md)。439 条重放仅恢复五篇（原确认四篇及原摘要明确等离子体片的 Cassini 土星射电论文），其余 434 条决定/成员不变；四篇负例仍过滤。最终源码全量 648 passed，Golden 3/3 及适用 gate 通过。本记录上述数字和模型运行仍是修复前复核事实，不用修复后的结论替换原始记录。
