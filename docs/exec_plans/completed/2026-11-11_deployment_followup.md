# 计划：2026-11-11_部署收尾

## 目的 / 大图景
修复严格验收发现的浏览器路径、初始化隔离和文档配置三项遗漏。

## 背景与定位
已有项目独立 Python 和 .venv，UI gate 需要手动环境变量；初始化脚本仍尝试 Homebrew。

## 工作范围
两个 shell 入口、启动脚本回归测试、README、PROJECT_CONFIG 说明及治理记录。

## 非目标
不改变模型运行配置，不修改系统环境或 iCloud 输出，不执行真实文献生成。

## 进度
- [x] 普通入口自动设置项目浏览器路径并保留显式覆盖
- [x] 初始化脚本使用兼容 Python，隔离安装并支持重复运行
- [x] 同步文档，执行回归与 gate，归档计划

## 计划中的工作
1. 修复运行入口。
2. 修复 bootstrap 并验证新建和重复运行。
3. 更新说明并完成验收。

## 具体步骤
1. PLAYWRIGHT_BROWSERS_PATH 默认指向项目 tmp/playwright-browsers。
2. 选择显式 PYTHON、项目运行时、已有 .venv、系统兼容解释器；所有安装限定项目环境。
3. 移除 Homebrew 安装和系统 PDF 链接，生成项目包装器；安装失败直接返回失败。
4. 定向测试、真实 bootstrap 重跑、doctor、default/UI gate。

## 发现与意外
当前 UI 使用 cgi，Python 3.13+ 不兼容，明确支持 3.10–3.12。

配置说明由 Python 生成器重建；同步修复生成器的过时模型说明，防止 UI 保存配置后恢复旧文字。

## 决策记录
复用有效 .venv；对旧的损坏环境报错并要求先备份，不自动覆盖。PDF 包装器写入前移除旧链接，避免写入链接目标。

## 结果与复盘
三项部署遗漏均已修复。普通入口自动提供项目内浏览器路径；bootstrap 仅安装到项目环境、兼容重复执行且正确报告失败；文档及配置 Markdown 生成器同步移除过时默认模型说明。系统环境和私人输出库未修改。

## 验证
- shell 语法检查、git diff --check：通过。
- 新增脚本回归 5 项与配置生成回归 1 项；定向测试共 17 项通过。
- 实际 bootstrap 重跑成功：tmp/deployment-audit/bootstrap-fixed.log。
- doctor --consistency-only：通过。
- default gate：通过，371 tests passed；golden 3/3；tmp/deployment-audit/default-fixed.txt。
- 清除 PLAYWRIGHT_BROWSERS_PATH 后运行原始 UI gate：通过，39 项 UI 测试和五页面视觉审查通过；tmp/deployment-audit/ui-fixed.txt。
- 验收产生的标签计数已恢复，不纳入改动。
