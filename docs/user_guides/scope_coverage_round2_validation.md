# 领域筛选与正文覆盖二次修订验收

本轮承接 C1–C3，执行日期 2026-11-19。所有业务生成在临时项目中进行；主要验收采用确定性替身或已审响应重放，额外真实 Ollama 冷跑的失败与合法热缓存通过单独记录。没有发布、推送或全量清缓存。

## 基线与红测

R0 保存工作区 status、tracked diff、343 个已存在文件的哈希和压缩快照，包括未跟踪文件。现有大量改动属于任务前成果，不把 HEAD 差异当作本轮差异。运行证据在 `tmp/scope_coverage_round2/`；本文保留可长期阅读的摘要。

初次全量测试误收集了展开的 Python 基线快照，产生 2 个 collection error；把快照改为压缩文件后重新运行，得到 **525 passed、4 个新增反例失败、51 warnings、28.12s**。单独红测 4 failed，原因分别是 C1 的错误参考覆盖和 C2/C3 的 uncertain 决策，均非构造/导入问题。

| 合成反例 | 修复前 | 修复后 |
| --- | --- | --- |
| C1：Results 下 30 段作者年份开头、DOI 结尾的叙述 | 5887 字符中科学 596、参考 5291，错误 complete | 科学 5887、参考 0，全部科学块有原文证据后 complete；空证据仅修复一次，仍空则失败并保存 manifest |
| C2：Energy-dependent transport of solar energetic particles | uncertain，full 来源丢弃 | include，full/topic_filter/watchlist 均保留，历史读取同样保留 |
| C2：Magnetic reconnection in the magnetotail plasma sheet | uncertain，full 来源丢弃 | include，三种来源模式与历史读取保留 |
| C3：Storm-time density response；Thermospheric density does not increase | uncertain，full 来源丢弃 | include；科学结果否定不改变领域对象 |

这些 DOI/数值用于合成边界测试，不是外部论文事实。`complete` 只表示输入区间按契约完成处理，不证明所有科学事实或跨句推理正确。

## 最终行为与缓存兼容

`source_sections.py` 的 sections-v2 判定记录区段类型、偏移、完整区段哈希、规则版本与原因。Results/Discussion/Conclusions 及中文章节不可降为参考材料。参考豁免必须证明完整条目结构；混合正文、无法证明的格式均走科学/未知路径。长参考列表和半条续行继承完整区段证明，不按每个子块重新猜测。

规划、请求、空证据校验和块缓存使用同一区段身份。capacity-v5 校验区间连续性、完成状态及参考身份；上层文章/深读成功缓存还绑定准确来源哈希。旧 chunked 上层成功不能直接复用；direct/人工/Codex 既有策略保留。v4 块命名空间保留，按当前上下文重验原文 ID/摘录，安全事实可复用，错误空参考重做。句子分片改为保留小数点/DOI，受影响的旧片段需重新抽取。

已写笔记若指向旧版、丢失或未完成 manifest，会重新分析；失败返回旧内容并将内存覆盖状态置 unknown，不将它计成新版成功。失败回退禁止写出格式修复或更新时间戳，以保留原笔记字节。旧笔记没有覆盖记录时仍为 unknown，不臆造完整覆盖。

领域规则 scope-v4 由 `monitor_scope.py` 统一提供，`topics.py` 的锚点直接采用该决策。主题映射继续在 `config/topics.json`，来源主题/分数/噪声约束保留。强对象涵盖太阳/日球层、磁层/磁尾、辐射带、明确波模、电离层、热层、耦合、行星空间环境；语义变体支持大小写、复数和常见连字符。裸 prediction/operational/scintillation/chorus、电子密度和宽泛机器学习不自动成为强领域证据。缺摘要允许补取复判；历史 scope/notes 不作为准入真相，不删除数据库记录。

否定只在局部领域关系上生效：unrelated/not related/do not study、仅作背景等不能提供领域桥接；not increase、without assuming、unlike previous、unaffected 等科学命题仍可保留明确研究对象。标题摘要共用规则，非空间对象同样接受关系否定判断。复杂语义仍采用保守规则，手动相关 AI 深读不经过自动监测准入。

## 回放与自审闭环

业务回放复制必要配置并排除 local.paths.json，显式验证 output/data/log/state 的解析路径。真实 pipeline 保留 scope、分块、完成判定、缓存、渲染、索引和重载；仅替换网络来源及模型响应。

- 新抓取 4 篇、保留 3 篇；额外投放旧弱词记录后数据库 4 篇，周报仍仅 3 篇。missing-source 只包含合格且缺摘要的记录，显式测试与实际队列一致。
- 合法热缓存复用块与文章/深读分析。投放旧错误上层成功及空参考后重新分析；某科学块失败时旧笔记不改，恢复仅重做该块和最终合成；RunEvents 无剩余工作量。
- 长纯参考无模型事实即可覆盖；多种预算、中文英文、编号/大小写、删除标题、混合引用、前序三 DOI 反例均受测。前序完整摘录和 ETA 测试继续通过。
- 本地真实源材料离线回放：`10.1029/2025ja034386`，Unusual Disturbed Thermospheric Wind Caused by Polar Convection at Mohe During 2025 New Year Storm，来源 local_pdf_full_text，23887 字符；512/2048 字节预算分别 57/16 块，科学 23887、参考 0，清洗前后均 23887 字符。对现有缓存源做切块/清洗，检查 introduction、末段 Summary 的四条结论和冲突声明保留。该缓存已经过旧抽取器清洗，部分词粘连，不能据此证明原 PDF 参考页抽取正确；纯参考边界由合成测试补足，未调用真实模型。

自审以 R0 快照为参照重新检查 source→切块→请求/缓存→完成→文章/深读→笔记复用链，以及新抓取/历史/周报/missing-source 链。发现并关闭：

| 问题 | 风险与修复 | 证据 |
| --- | --- | --- |
| 旧笔记跳过新版成功缓存审查 | 错误 complete 可绕过重分析；加入 manifest 复核并同步本地工作量规划 | R5 先红测，再验证旧 manifest/上层缓存都重做最终合成 |
| 小数点拆断否定/限定句 | 1.5 被断开；分片只识别实际句末，保留完整小数命题 | R5 红测后修复，英文/中文混合原文可完整重拼 |
| 被否定的非空间对象仍触发排除 | 与 laboratory optics 无关的科学研究误杀；非空间对象也应用关系判断 | R5 成对语义红测后修复 |
| 失败回退重渲染改变旧笔记时间戳 | 原来测试运行过快掩盖字节变更；回退禁写 repair，安全笔记内容保留 | 全链路失败前后字节比较，不只比较正文 |
| 科学过程独立性与研究关联否定混同 | “Thermospheric density is unrelated to solar activity” 应保留，而 “ionosphere is unrelated to this study” 不可准入；收窄后置否定到研究关联及背景用途 | 末次补测先 2 failed，再 5 passed，覆盖中英文与 background only |
| 熵门禁超预算/兼容导入未使用 | 不提升预算；合并重复关键词分支、来源策略与清洗扫描，保留兼容入口 | 最终 entropy-check 要求零 issue |

补测还覆盖坏 current coverage、缺口/未知状态、准确 source_hash、否定桥接、明确对象的合理变体和无摘要恢复。独立自审是执行者切换审核视角后的复查，未使用另一个 agent；它不构成对无限科学输入的形式化保证。

## 最终验收记录

最终代码变更后重新执行。default gate 确实调用全量 pytest（未跳过），作为最终全量结果，避免再重复相同运行。

| 检查 | 结果 |
| --- | --- |
| 计划列明定向测试 | exit 0；230 passed、29 warnings、7.67s（final_targeted.log） |
| 全量 pytest | default 内 exit 0；637 passed、55 warnings、31.79s；新增 112 项，原 525 项保留 |
| doctor --consistency-only | exit 0；无警告 |
| golden-eval | exit 0；3/3，updated=0；default 再次 3/3 |
| real-eval --check-fixtures | 原始 shell CLI exit 0；合法热缓存，2/2 cases、4/4 artifacts、updated=0。另有已审响应离线重放 4/4；空缓存实际模型尝试 exit 1，详见下节，不算冷模型通过 |
| entropy-check | exit 0；issues=0；预算与 R0 逐字一致 |
| harness-audit --no-write-report | exit 0；10/10、0 warnings、0 findings |
| harness-check --profile default | exit 0；overall=ok，资源/pytest/audit/计划/docs/Golden 全部通过，32.45s |
| 非空隔离 output gate | exit 0；扫描 5 个业务 Markdown，tag_governance/tag_output_review 均 ok，issues=0；样例输出目录共 64 个文件 |
| git diff --check / 工作区副作用审计 | exit 0；R0 对比配置/标签/预算/fixtures 无变更；私人输出最终验收前后 3747 文件 SHA-256 全同；所有归档链接另复核 |

没有改 UI/进度显示，因此本轮不要求 UI gate。没有更新 Golden 或真实 fixtures，没有修改研究偏好、provider、路径、标签资产或维护预算。必需项均通过后归档；额外冷模型失败作为已知模型运行限制保留，不把正确拦截非法 ID 当作覆盖成功。

## 真实案例检查的执行边界

直接在空隔离缓存执行 `./scripts/run_science_monitor.sh real-eval --check-fixtures` 曾 exit 1（117.72s）：实际 `ollama_api / qwen3.8:27b-mxfp8` 重新生成 ResNet 文本，与已认可 fixture 不同；漠河第三科学块连续两次给出不在目录中的片段 ID，被守卫正确拒绝，pending manifest 覆盖科学 12619、failed 11268，不能称为 complete。没有接受漂移文本或更新 fixture。该额外冷模型尝试不是通过记录。

随后按计划允许的确定性验收，重放前序已审核的实际来源和 provider 响应：`tmp/weekly_bugfix/real_project/state/data/` 中已认可的 ResNet/Mohe payload 与原文 quote，分别绑定 43460/23887 字符的准确 source_hash。完整源文本、原 DOI 拼写、主题和元数据保留；旧证据只映射到当前原文片段，跨 500 字符边界时选取覆盖该原摘录的完整当前片段，每个响应仍最多六条。所有 scope、分块、ID/quote 校验、覆盖完成、渲染、CLI fixture 比较均为真实代码，只有来源 I/O 和 provider 响应重放；旧上层 coverage 没有搬成新版。离线首次尝试发现旧摘录跨新片段边界，适配器改为完整片段覆盖；另一次仅 manifest 文件名有差异，定位为元数据 DOI 大小写与前序已审核输入不同，恢复原始录入拼写后内容及元数据完全匹配。

`recorded_real_eval.py` 经 `dispatch_command` 执行同一 `real-eval --check-fixtures`，exit 0、2/2 cases、4/4 artifacts、updated=0。然后用这些经当前代码重验的合法热缓存，再运行未替换 provider 的原始 shell CLI，独立验证热复用及四份 fixture。结果另记于最终矩阵。合法缓存中的旧模型输出不代表当前模型冷跑重现相同结果；本轮确定性修复不保证模型每次返回有效 ID 或复现逐字相同的科学表述。

## 交付与审计结论

C1 最终合成反例：5887 字符、10 个源块，scientific_evidence=5887、references_only/pending/failed=0，complete；12 次替身调用包含层次归并，不是实际性能数据。C2/C3 原正例在三种模式下均 include/kept=True，历史读取 True。期刊范围、偏好和手动 AI 深读策略未改变。

相对 R0 的源码变更限于 `analysis_capacity.py`、`source_sections.py`、`monitor_scope.py`、`topics.py`、`llm.py`、`article_source_text.py`、`article_summaries.py`、`summary_coverage.py`、`summary_work.py`；新增 `tests/test_scope_coverage_round2.py`（112 项）。治理及规则说明同步 AGENTS/ARCHITECTURE/矩阵/审核规则/模块地图/文档索引/看板与计划。本轮全部配置、PROJECT_CONFIG、标签资产、维护预算、Golden 和真实 fixture 相对 R0 逐字不变，既有未提交/未跟踪成果保留。

输出隔离证据分为两部分：pytest 自动隔离根仓库输出，Golden 使用自己的临时输出，业务回放不包含私人路径覆盖；最终验收开始前与结束后，对真实输出库 3747 个文件做 SHA-256 对比，无增删改。此前阶段未保存私人输出库完整哈希，因此不把后半程哈希证明夸大到整轮；整个任务的写入路径受上述隔离约束。

适用门禁已通过，未关闭的本轮 High/Medium correctness 问题为零。未运行 UI gate（没有 UI 改动），未发布/提交/推送。模型冷跑可拒绝或生成不同措辞，语义判断与不规则 PDF 抽取仍需原文核对。本轮归档不等于正式发版；后续发布仍执行 release checklist。

归档后复查：active 计划为 0，completed 为 135；归档计划完整结构及 R0–R6 勾选通过；Docs issues=0，Harness audit 10/10；检查 165 个本地 Markdown 链接，缺失 0；`git diff --check` 通过。计划见 [归档计划](../exec_plans/completed/2026-11-19_scope_and_coverage_bugfix_round2.md)，运行证据见 `tmp/scope_coverage_round2/archive_verification.txt`。
