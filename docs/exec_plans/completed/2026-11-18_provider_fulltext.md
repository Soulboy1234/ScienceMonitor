# 计划：2026-11-18_provider_fulltext

## 目的 / 大图景
- 有全文时仅 Codex 使用节省 token 的截取策略，其他后端使用完整可用正文。

## 背景与定位
- 当前总结证据包和提示词均压缩正文，Ollama 深读及重试也会压缩；工作区已有用户改动，增量修改。

## 工作范围
- 单篇来源传递、提示词、Ollama 深读上下文、缓存键、回归测试和提示词文档。

## 非目标
- 不重写私人输出库，不修改模型物理上下文或输出 token 上限，不改变全文获取安全校验。

## 进度
- [x] 核对来源与分析链路
- [x] 实现 provider 策略和回归测试
- [x] 运行测试、golden eval 和默认 harness，记录结果

## 计划中的工作
- 保留完整正文到分析入口，只在 Codex prompt 中压缩。
- 本地深读和格式重试保留全文。
- 更新缓存版本和文档。

## 具体步骤
1. 补充覆盖正文中段、尾段与 provider 差异的测试。
2. 修改来源传递和提示词，执行定向与全量测试。
3. 执行 gate 并归档计划。

## 发现与意外
- SummarySourceMaterial 已保存 scientific_text，可直接使用而无需重抓。

## 决策记录
- provider=codex_local 保持原 token 节省策略；其他后端取消主动字符截取。模型容量设置仍有效。
- 既有笔记默认复用语义保持，用户可强制重做生成。

## 结果与复盘
- 单篇完整正文独立传递，非 Codex 分析及重试不再主动截取；本地 PDF 总结读取全部页。Ollama 深读各阶段保留可用全文，缓存版本已更新。
- 未操作私人输出笔记；已存在笔记仍按复用设置保留，需要重做时关闭“跳过已生成总结”。

## 验证
- 定向测试：101 passed。
- 全量 pytest：401 passed（仅既有 deprecation warnings）。
- golden-eval：3/3。
- doctor --consistency-only：无警告。
- harness-check --profile default：overall=ok，含全量测试及审计。
- git diff --check：通过。
