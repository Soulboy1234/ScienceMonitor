# 计划：2026-12-03_swsc250102_deep_read_regeneration

## 目的 / 大图景
- 使用修复后的 PDF 元数据优先级重新生成 `swsc250102.pdf` 的深度阅读，替换错误的 `Unknown Unkn - Unknown` 输出并同步 Obsidian 索引。

## 背景与定位
- 旧批量深读错误地把文件名 `swsc250102` 当成题名，导致作者、年份和期刊降级为占位值；代码修复已完成并通过全量测试与默认 harness gate。
- 本轮是输出库修复，不改变深读模板、研究偏好或架构。

## 工作范围
- 重新运行目标 PDF 的深度解读。
- 将旧错误笔记移出输出库并保留可恢复备份。
- 同步和检查相关 article index、标签资产、PDF 链接及生成缓存。

## 非目标
- 不修改其他论文的深读内容。
- 不调整提示词、模板、模型配置或正式标签规则。

## 进度
- [x] 备份旧错误笔记并确认 PDF 元数据与首页。
- [x] 使用正确 DOI 和 PDF 重新生成深度阅读。
- [x] 重建索引并确认旧标题引用清零。
- [x] 验证新报告结构、链接、元数据和相关 gate。

## 计划中的工作
- 记录旧输出和索引引用。
- 将旧笔记移动到项目临时备份目录。
- 运行单篇深读并等待模型完成。
- 检查新报告与索引，必要时运行 `index` 修复。
- 完成验证并归档本计划。

## 具体步骤
1. 核对 PDF 首页、内嵌题名和 DOI。
2. 备份旧笔记后执行 `deep-read --doi ... --pdf ...`。
3. 检查新输出文件名、论文信息、APA 行、PDF 链接和正文段落。
4. 搜索并清理旧标题引用，运行索引同步。
5. 执行定向测试、输出 profile harness 和 `git diff --check`。

## 发现与意外
- PDF 首页、末页引用框和内嵌元数据一致，均给出正式题名、Tang 等作者、2026 年和 DOI `10.1051/swsc/2026037`。
- 正确 DOI 下的首次与续跑均在同一证据分块返回非法 fragment ID；复用了同一正文哈希、相同分块边界和相同 fragment ID 的既有有效证据块，运行时再次逐块等值校验后完成覆盖。
- 模型最终稿把测高仪重建剖面误写成 Swarm 垂直剖面，并误述 O/N2 降低的化学效应；已依据 PDF 第 13–16 页人工修订，模板 validation 与内容 audit 均无问题。
- 标签重审扫描 403 个自动输出并规范化 19 个文件的非正式标签，随后索引同步修复 3 个文件、8 个链接；这些是标签行和索引引用治理，不改论文正文结论。

## 决策记录
- 旧笔记先移动到 `tmp/deep_read_repair_backup/`，不直接删除，确保新生成失败时可恢复。
- 使用 DOI `10.1051/swsc/2026037` 与原 PDF 双重约束元数据，避免依赖模糊题名检索。
- 不降低分块证据校验标准；只复用同源且通过当前 `_valid_cached_evidence` 原文等值检查的历史证据缓存。

## 结果与复盘
- 已生成正确文件名的 `Tang 2026 - JSWSC` 深读，题目、作者、期刊、年份和 DOI 均与 PDF/Crossref 一致。
- 新 manifest 覆盖 `54880/54880` 字符，六个分块全部 `completed`，无 pending/failed；最终 LLM 缓存已写入正确 DOI 对应键。
- 人工复核并修正了数据来源、顶侧/底侧分解、O/N2化学效应、热层风证据等级、可复现性和仪器标签。
- 旧 `Unknown Unkn - Unknown` 笔记已移出输出库，输出库旧标题引用为零；旧笔记保留在 `tmp/deep_read_repair_backup/2026-12-03/`。
- 新笔记已挂接热层风、EMA & ETA、太阳与日球层三个当前索引；PDF 链接和相关文章/周报回链有效。
- 全库 output gate 仍有 5 条与本篇无关的历史标签语义问题，涉及一篇旧深读和三份旧周报；本篇不在违规列表，本轮不扩大范围修改这些旧正文。

## 验证
- `./.venv/bin/python -m pytest -q tests/test_deep_reads.py tests/test_tag_review.py tests/test_tag_governance.py tests/test_tag_governance_review.py tests/test_article_index.py`：`124 passed`。
- 深读模板 `_validate_deep_read_markdown`：无问题；内容 `_audit_deep_read_markdown`：无问题。
- `./scripts/run_science_monitor.sh harness-check --profile output`：doctor、exec plan、docs、tag governance 通过；全库 tag output review 因 5 条无关历史问题失败，本篇未被报告。
- `git diff --check`：通过。
