# 计划：2026-12-01_周报运行状态可读性

## 目的 / 大图景
- 将周报 UI 中挤在单行的运行指标改为有标题、有解释的分组卡片，让用户能区分任务、采集、总结、材料、模型和来源请求等不同口径。

## 背景与定位
- 真实周报失败后，页面把二十余项指标用中点串成一个段落；“失败”“分析未完成”“缺材料”“覆盖未完成”等不同含义混在一起，无法快速判断故障位置。
- 服务端负责首屏 HTML，前端 JavaScript 负责轮询后的实时刷新，两处必须保持同一结构和措辞。

## 工作范围
- `src/sciencemonitor/config_ui_result_cards.py`
- `src/sciencemonitor/ui_assets/config_ui.js`
- `src/sciencemonitor/ui_assets/config_ui.css`
- `tests/test_config_ui.py` 及必要的 UI review 测试

## 非目标
- 不改变周报统计口径、run event 数据结构、任务执行逻辑或历史运行数据。
- 不重新运行真实周报，不修改 Obsidian 输出库。

## 进度
- [x] 定义稳定的指标分组、名称和说明。
- [x] 同步实现服务端首屏与前端实时刷新布局。
- [x] 补回归测试并完成 UI 视觉与功能验证。

## 计划中的工作
- 把状态信息拆为任务概况、采集筛选、单篇总结、材料与覆盖、模型动作、来源请求诊断。
- 每项指标显示名称、当前值和一句口径说明。
- 让来源请求失败保持诊断含义，不与论文处理失败混为一谈。
- 在窄屏下改为单列，桌面端使用自适应网格。

## 具体步骤
1. 为服务端状态卡生成分组语义 HTML，并用测试固定标题与说明。
2. 让前端轮询生成完全一致的分组结构。
3. 添加响应式样式，运行定向测试、全量测试和 UI harness。
4. 补充结果与验证并归档计划。

## 发现与意外
- 当前真实失败状态同时存在“失败 7”“分析未完成 1”“缺材料 6”；复核运行事件后确认前者是互斥论文结果总数，后二者分别解释其模型失败与材料缺失组成，必须分组说明而不能合并。
- UI 视觉 harness 的默认周报截图只显示状态卡顶部，因此另用当前真实状态对完整状态卡及后两组分别截图复核。

## 决策记录
- 保留所有现有指标，但按口径重组；不通过删除信息换取简洁。
- 说明文字直接可见，不只依赖 hover tooltip，保证移动端和无障碍阅读可用。

## 结果与复盘
- 周报运行状态已拆为六组响应式卡片：任务概况、采集与筛选、单篇总结结果、材料来源与分析覆盖、模型与本轮动作、来源请求诊断。
- 服务端首屏和前端实时刷新使用同一组标题、指标名称与说明；当前真实失败记录已经在重启后的 UI 中验证。
- 没有改变任何运行事件字段或统计口径，也没有重跑周报或修改输出库。

## 验证
- `./.venv/bin/python -m pytest -q tests/test_config_ui.py tests/test_config_ui_review.py tests/test_config_ui_functional_review.py tests/test_config_ui_visual_review.py`：39 passed。
- `./.venv/bin/python -m pytest -q`：662 passed。
- `./scripts/run_science_monitor.sh harness-check --profile ui`：overall=ok，功能与视觉 review 均通过。
- `./scripts/run_science_monitor.sh harness-check --profile default`：overall=ok，Golden 3/3。
- `git diff --check`：通过。
