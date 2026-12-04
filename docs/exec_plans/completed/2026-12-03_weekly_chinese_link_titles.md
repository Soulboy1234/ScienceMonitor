# 计划：2026-12-03_周报中文链接标题

## 目的 / 大图景
- 将周报中的论文入口统一显示为中文标题，同时保留原始英文标题供核对。

## 背景与定位
- 当前周报的概览、推荐、主题、期刊和证据引用混用英文标题或作者年份作为链接锚文本，影响中文阅读体验。
- 本轮只调整周报显示文本，不改变链接目标、论文筛选、证据契约或输出目录。

## 工作范围
- 修改周报及证据引用的文章链接渲染逻辑。
- 补充回归测试并同步周报 Golden fixture。
- 运行输出格式相关测试、Golden eval 和默认 harness gate。

## 非目标
- 不修改单篇总结文件名或 Obsidian 链接目标。
- 不重写既有私人输出库中的历史周报。
- 不改变中文标题的生成逻辑。

## 进度
- [x] 统一周报文章链接的中文锚文本及英文回退。
- [x] 补充推荐区与证据引用回归测试。
- [x] 同步 Golden fixture 并完成治理验证。

## 计划中的工作
- 集中定义周报总结链接的显示规则。
- 推荐区保留英文原标题，中文标题承担链接入口。
- 更新测试和 Golden fixture。
- 完成全量测试、Golden eval、默认 harness gate 与 diff 检查。

## 具体步骤
1. 修改 `report_evidence.py` 和 `reporting.py` 的链接渲染入口。
2. 在 `tests/test_reporting.py` 覆盖普通周报区块、推荐区和证据引用。
3. 更新 `evals/golden/daily_report.md` 后重新运行相关 gate。

## 发现与意外
- Golden eval 的唯一初始漂移是预期的中文锚文本变化；同步 fixture 后三类输出全部通过。
- 工作区原有 `config/pending_tags.json` 与 `config/tag/pending_tags.md` 改动，与本任务无关并保持不动。

## 决策记录
- 中文标题存在时一律作为周报论文链接锚文本；缺失时回退原始标题，避免空链接文字。
- 推荐区不把中文链接放在“英文题目”字段内，而是保留英文纯文本并让“中文题目”可点击。

## 结果与复盘
- 周报概览、当前工作重点、事件过程、工作启发、推荐论文、主题、期刊汇总和证据引用的文章入口已统一显示中文标题。
- 英文原标题仍在推荐区保留为普通文本；Obsidian 目标路径和证据内容均未改变。
- 无残留问题，不需要新计划。

## 验证
- `./.venv/bin/python -m pytest -q tests/test_reporting.py tests/test_weekly_run_quality.py`：43 passed。
- `./.venv/bin/python -m pytest -q`：665 passed。
- `./scripts/run_science_monitor.sh golden-eval`：3/3 passed。
- `./scripts/run_science_monitor.sh harness-check --profile default`：overall=ok。
- `git diff --check`：通过。
