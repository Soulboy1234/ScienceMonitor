# Report Review Rules

## 目的

这份文件集中记录 `ScienceMonitor` 报告生成后的格式审核规则。

它解决的问题是：报告格式不能只靠 prompt、模板说明或人工记忆约束。单篇总结、周报和深度解读在进入最终输出前，都应该经过确定性的本地审核层。

## 分层原则

报告格式治理分四层：

1. `config/templates/*.md`
   控制最终 Markdown 的静态骨架，包括区块顺序、固定标题和占位符位置。

2. `docs/workflow_specs/*_template_guide.md`
   说明模板如何编辑、哪些标题和占位符是硬契约。

3. Python 审核层
   对模型、人工网页中转和模板渲染后的 Markdown 做确定性修复与校验。这里负责动态规则，例如编号换行、旧说法清理和状态标签边界。

4. 测试与 eval
   固化规则，防止格式约束在后续重构中回退。

不要把动态规则只写进 prompt 或模板说明。prompt 可以引导输出，模板可以表达骨架，但最终稳定性必须由 Python 审核层和测试兜底。

## 共同规则

- 渲染后不得残留 `{{placeholder}}`。
- 必需标题和固定区块不能缺失。
- 生成后应进入“审核 -> 自动修正 -> 再审核”循环。
- 如果审核循环无法在限定轮数内修正，程序应报错，而不是静默写出坏格式。
- 真实生产输出和 eval 输出的链接语义应区分；eval 输出不能伪装成生产态 Obsidian 挂接结果。
- 人工网页中转结果不能绕过本地审核层。

## 单篇总结

### 模板层

模板 source of truth：

- `config/templates/article_summary_template.md`

模板控制：

- APA / 资源行 / 正文 / 补充信息 / 引用 / 好句子 / 关联报告的展示顺序
- `- 「补充信息」`
- `- 「文中引用」`
- `- 「好句子」`
- `- 「关联报告」`
- `记录时间戳:`

### Python 审核层

主要入口：

- `src/sciencemonitor/article_summaries.py::_run_article_summary_review_loop`
- `src/sciencemonitor/article_summaries.py::_autofix_article_summary_markdown`
- `src/sciencemonitor/article_summaries.py::_validate_article_summary_markdown`

审核规则：

- 单篇总结必须有正文概括，不能保留空泛套话。
- 摘要级总结必须包含 `#信息来源/仅摘要`。
- 摘要级总结的补充信息必须明确说明“当前总结仅基于摘要和元数据生成”。
- 全文级总结不应保留 `#信息来源/仅摘要`，除非补充信息明确仍为摘要边界。
- 补充信息不能保留“结果片段”这类旧表述。
- 标签仍由 `config/focus_tags.json` 和标签执行层归一化，不由模板决定。

### 测试护栏

主要测试：

- `tests/test_article_summaries.py`

重点覆盖：

- 自定义模板是否真正控制展示顺序。
- 模板缺少必需占位符时是否快速失败。
- 摘要级总结是否自动补 `#信息来源/仅摘要` 和来源说明。
- 旧表述和空泛正文是否被审核层拦截。

## 深度解读

### 模板层

模板 source of truth：

- `config/templates/deep_reading_report_template.md`

模板控制：

- `# 论文深度阅读报告`
- `## 论文信息`
- `### 一句话总述`
- `## 论文详解`
- `### 为什么做`
- `### 如何做`
- `### 关键结果`
- `### 新意与贡献`
- `### 局限性`
- `### 可复现性`
- `### 与已有工作的关系`
- `## 总结`
- `### 最终结论`
- `### 补充信息`
- `记录时间戳:`

### Python 审核层

主要入口：

- `src/sciencemonitor/deep_read_markdown.py::_run_deep_read_review_loop`
- `src/sciencemonitor/deep_read_markdown.py::_autofix_deep_read_markdown`
- `src/sciencemonitor/deep_read_markdown.py::_audit_deep_read_markdown`
- `src/sciencemonitor/deep_read_markdown.py::_validate_deep_read_markdown`

审核规则：

- `为什么做` 必须直接陈述“作者要解决的问题是：...”，不写“不是……而是……”。
- `关键结果` 必须包含四个 `####` 四级标题：
  - `#### 硬结论`
  - `#### 次级结论`
  - `#### 合理推论`
  - `#### 需进一步研究讨论的结论`
- `关键结果` 四级标题后必须换行，编号列表必须逐条分行。
- `新意与贡献` 不写“不是……而是……”或“不在于……而在于……”；直接写新意和贡献。
- `补充信息` 的小标题后必须换行，编号列表必须逐条分行。
- 中文强调优先使用双引号。
- 旧英文模板标题和旧版报告区块不得出现在最终报告中。
- 深度解读不继承单篇总结的 `信息来源/*` 状态标签；这类标签只描述单篇总结的证据边界。
- eval 输出中的 PDF 和单篇总结链接应使用 eval 目录内可解析的本地链接；生产输出才使用 Obsidian 挂接语义。

说明：

- `关键结果` 的四个四级标题虽然是稳定结构，但当前由 `{{key_results}}` 字段的 Python 归一化层生成，而不是直接写死在模板中。这样可以让审核层处理网页人工中转或 LLM 返回的旧格式，并避免模板和字段内容重复。

### 测试护栏

主要测试：

- `tests/test_deep_reads.py`

重点覆盖：

- `为什么做` 的直接问题陈述。
- `关键结果` 四个四级标题和编号换行。
- `新意与贡献` 的否定转折清理。
- `补充信息` 小标题和编号分行。
- eval 链接语义。
- 深度解读不继承 `信息来源/仅摘要`。
- 自定义模板是否真正控制展示顺序。
- 模板缺少必需占位符时是否快速失败。

## 周报

### 模板层

模板 source of truth：

- `config/templates/daily_report_template.md`

模板控制：

- 顶部元信息
- `## 周报信息`
- `## 今日概览`
- `### 本周重点方向分布`
- `### 整体观察`
- `### 与当前工作相关的重点`
- `## 文章推荐`
- `### 推荐论文`
- `### 建议重点关注的事件或物理过程`
- `### 对当前工作的可能启发`
- `## 主题推荐`
- `## 各期刊主题汇总`
- `## 其他`
- `### 未完成或未获取摘要/全文的文献`
- `### 附注`

### Python 审核层

主要入口：

- `src/sciencemonitor/reporting_template.py::run_report_review_loop`
- `src/sciencemonitor/reporting_template.py::autofix_report_markdown`
- `src/sciencemonitor/reporting_template.py::audit_report_markdown`

当前审核规则：

- 折叠多余空行。
- 避免三级标题与后续表格或列表之间出现多余空行。
- 确认模板必需标题和占位符已被正确渲染。
- `## 周报信息` 下必须有期刊统计表。
- `### 本周重点方向分布` 下必须有“重点方向 / 文章数 / 重点期刊”表。
- 缺失主题推荐时，必须明确写出“无共同主题”。
- 未完成或未获取摘要/全文的文献必须以列表形式展示，不再写散乱说明块。

- 主题提示词、schema 和正文共用 `reporting_support.py` 的主题成员集合；每个 topic_insight 返回完整 paper_indices。编号缺失、重复或不匹配时丢弃该主题模型分析，回退到该组已有单篇总结。链接展示全部成员，避免分析与引用集合不同。
- topic_recommendation_count 为正文实际展示数（最多4个），topic_candidate_count 为候选数。
- 推荐理由优先使用具体的单篇 recommendation；过短或套话字段回退到已有核心结论，不再拼接通用阅读建议。

当前仍未做“真实内容正确性”的强审核；本轮先把新版周报结构、格式和统计组织稳定下来，后续在真实周报案例校准后再增强内容层 gate。

### 测试护栏

主要测试：

- `tests/test_reporting.py`

重点覆盖：

- 自定义模板是否真正控制展示顺序。
- 模板缺少必需占位符时是否快速失败。
- 周报审核是否能收敛表格、列表和章节间的多余空行。
- 新版周报是否稳定输出信息表、方向表、文章推荐、主题推荐和期刊汇总。

## 修改规范

以后新增或修改报告格式规则时，按下面顺序处理：

1. 如果是静态结构，先改对应 `config/templates/*.md`。
2. 如果是动态格式或语言质量边界，先改 Python 审核层。
3. 同步更新对应 template guide 和本文件。
4. 补或更新测试。
5. 如输出基线发生预期变化，更新 `golden-eval` 或真实案例 fixture。
6. 运行至少一层 gate：
   - 格式/文档改动：`git diff --check`
   - 代码或测试改动：`./.venv/bin/python -m pytest -q`
   - 涉及 harness：`./scripts/run_science_monitor.sh harness-check`


### 周报科学结论与引用边界

- 正式正文中的旧 Paper N 必须经允许成员校验后转换为作者链接；组外编号使整个主题回退，不能只删编号保留结论。
- 新主题与期刊结论必须绑定代码分配的原始总结片段；使用摘录式首版契约，不能用模型自写引文证明自己。
- 对新旧总结统一选取具体结果句，空泛 one_sentence 可从已有正文回退；无可靠句时写明不足并提供链接。同一论文多标签不重复描述发现，单篇不推断期刊趋势。
- 周报标签审核使用该条目自己的链接笔记/材料，不能借用报告开头或其他论文证据。太阳极区不当作地球极光；正式太阳极区磁场入口在 formal_tags.md。
- 周报信息期刊表头及期刊区块统一用“窗口内文章数”，不把 report-only 窗口样本称为“新增文章数”。“窗口内文章数”不等于新增入库数。来源仅摘要、全文可用、分析覆盖状态独立；旧笔记没有覆盖记录时保留 unknown。
- `sciencemonitor-analysis` 和 `sciencemonitor-summary` 注释随回链更新保留；摘要字段绑定正文哈希，手动改正文后不复用旧字段。

## 周报可靠性复核修订（2026-11-19）

- 周报 claim.text 只能等于代码持有的完整 `one_sentence` 或 `body` 字段；允许有限排版空白归一化，不允许子串摘取。字段不按句号、换行或长度拆分，以保留否定、条件、对象和单位。每条 evidence 都必须支持该完整字段，否则整条拒绝并回退到本组材料。
- 最终 Markdown 对直接构造的 ReportAnalysis 再校验；回退结论也保留完整父字段。自动生成、周报/分批缓存及人工导入共用校验。旧人工请求的片段上下文版本不符时须重新生成请求，原响应不覆盖。
- 来源块只有在完整作者/年份/DOI 条目结构支持时才可标为 references_only；科学或未知块空证据有一次有界修复，仍为空则 incomplete。覆盖 manifest 分列 scientific_evidence / references_only / pending / failed，未覆盖或失败区间不能晋升为 complete。
- 这些规则保证给定材料的可追溯性与完整摘录，不能证明全部跨句推理或论文科学真实性；不规则 PDF 后记可能保守失败并保留旧笔记。

选择模式：模型优先返回合法 evidence ID 并令 text 为空字符串，由代码取回完整字段；非空 text 仍必须等于每个引用的完整字段，错误非空文本不会被静默替换。schema 保留字符串字段，兼容严格 JSON provider 和已存在完整摘录响应。

二次修订：科学章节的完整区段身份必须传递到子块、规划、空事实、缓存与完成状态；参考章节标题本身不能证明混合正文可豁免。长纯参考续行继承经过完整结构验证的区段证据。capacity-v5 对区间连续性、区段版本和参考身份做校验；旧 chunked 成功/笔记 manifest 不能绕过复核。科学块空证据修复一次后失败，保留可恢复清单和旧笔记，失败回退不能写出重渲染时间戳。complete 表示按契约处理覆盖，不等于穷尽所有科学事实。

周报概览、主题、期刊按结构化条目逐篇排版。分批回复最多选 4 条，栏目预算由 `report_evidence.py` 约束，先校验原文和完整引用，再按论文身份选择。重复完整结论使用笔记链接回指。保留否定和适用条件，过长证据转为链接。
