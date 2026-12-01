# 计划：2026-11-11_本机环境重建

## 目的 / 大图景
在新电脑重建项目隔离环境，保留本机现有环境和 iCloud 文献输出。

## 背景与定位
复制的 .venv 指向不存在的旧 Miniconda，PDF 包装器和面板 app 带有旧项目路径。本机已有 Ollama 与 qwen3.8:27b-mxfp8。

## 工作范围
项目 .venv、data/runtime 下独立 Python 副本、tmp 中旧环境备份、PROJECT_CONFIG.md 的 Ollama 模型及同步 JSON、两个本地面板 app 的脚本路径及治理记录。

## 非目标
不修改系统或其他 Python 环境，不安装或替换 Ollama 模型，不修改私人输出库，不运行真实文献生成或自动修复。

## 进度
- [x] 备份旧环境并构建项目独立 Python 与 .venv
- [x] 安装锁定依赖、项目 PDF 包装器和隔离 Chromium
- [x] 更新 Ollama 模型并验证配置、PDF 与治理 gate
- [x] 记录验证结果和待处理旧路径，归档计划

## 计划中的工作
1. 保留旧 .venv，将现有可重定位 Python 运行时复制到项目内。
2. 建立 .venv 并仅向项目内安装依赖及浏览器。
3. 更新配置中的 Ollama 模型，保持 Codex 可选配置。
4. 检查输出目录存在，运行 doctor 和对应 harness 检查。

## 具体步骤
1. 旧环境备份到 tmp/migration_20261111/old_venv。
2. Python 副本放在 data/runtime/python312，虚拟环境使用该副本创建。
3. 安装 scripts/requirements/requirements-local.txt；生成指向本项目的三个 PDF 包装器；Chromium 下载到 tmp/playwright-browsers。
4. 修改 PROJECT_CONFIG.md 的 config/analysis.json 同步块 model，并同步机器配置。
5. 验证依赖、PDF 包装器、doctor、default/UI gate；真实生成留待后续业务验收。

## 发现与意外
- 系统 Python 3.9.6 不满足项目要求；不改动系统 Python。
- 旧面板 app 曾硬编码旧项目绝对路径，先告知具体路径，再备份并修复到当前项目目录，重签名验证通过。
- 当前 doctor 仅检查 Ollama 服务，不验证模型安装；另行读取模型列表确认。

- 首轮 default gate 的 pytest 误收集 Python 副本自带的 NumPy/Pandas 测试；已移除项目副本中不需要的第三方 site-packages，保留标准库和 .venv 独立依赖，未改动原始运行时。

- 两个 .app 原件保存在 tmp/migration_20261111/launchers；没有启动 app 或访问输出库页面。

- 精简 Finder 类 PATH 中无法找到 Codex；已先告知用户，再添加项目 .venv/bin/codex 到现有 ChatGPT app 内 CLI 的软链接，不修改全局 PATH 或本机安装。

## 决策记录
- 使用现有 Python 3.12 运行时的项目内副本，避免虚拟环境依赖应用缓存生命周期。
- 不执行可能安装系统 Poppler 的 bootstrap；用等效项目内安装步骤。
- 输出库仅检查路径存在，不扫描内容或生成文献输出。

## 结果与复盘
环境重建完成。项目使用独立 Python 3.12.14 和 .venv；Ollama 默认模型更新为 qwen3.8:27b-mxfp8，Codex 保持可选。两个本地 app 的旧路径已先告知后修复并验证签名。私人输出目录仅确认存在，未修改内部文件。真实 LLM 文献质量与完整业务任务未在本轮验证。

验收生成的 pending_tags.json 计数变更已还原，不纳入本次配置改动。后续需要 UI gate 时使用 `PLAYWRIGHT_BROWSERS_PATH="$PWD/tmp/playwright-browsers" ./scripts/run_science_monitor.sh harness-check --profile ui`，浏览器不安装到本机共享缓存。

## 验证
- Python 3.12.14，base_prefix 指向项目 data/runtime/python312；user site 禁用。
- pip check 通过，doctor 无告警；Qwen 模型已安装，Codex CLI 可执行（0.167.0-alpha.3.2）。
- 合成 PDF 的信息读取、文本抽取和 PNG 渲染全部通过。
- 所有浏览器和 pip 缓存限定在项目 tmp。

- 全量 pytest：365 passed（由 default gate 执行）；golden eval 3/3。
- harness-check --profile default：通过；日志 tmp/migration_20261111/harness-default.txt。
- harness-check --profile ui：39 项定向测试通过，结构/功能/五页面视觉审核均通过；日志 tmp/migration_20261111/harness-ui.txt。
- doctor --consistency-only：通过；git diff --check：通过。
- 两个 app：osadecompile 确认当前路径，codesign --verify --deep --strict 通过；未启动真实面板。

- 精简环境 doctor：无告警，codex_available=True、ollama_available=True；日志 tmp/migration_20261111/doctor-clean-env.txt。
