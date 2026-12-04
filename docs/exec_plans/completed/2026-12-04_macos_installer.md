# 计划：2026-12-04_macOS_安装包

## 目的 / 大图景
- 为非开发用户提供可双击运行的 macOS 安装介质，自动完成 ScienceMonitor 文件部署、独立 Python 3.12 环境、Ollama 安装与启动、默认模型拉取，以及启动入口和快速教程安装。
- 把当前“复制仓库后手工初始化”的开发部署方式扩展为可重复构建、可测试、不会携带私人运行态数据的分发流程。

## 背景与定位
- 当前仓库已有 `bootstrap_local_env.sh`、配置面板启动脚本和本地 AppleScript applet，但没有正式安装介质，也不负责安装 Python、Ollama 或模型。
- 当前开发机模型 `qwen3.8:27b-mxfp8` 未核实到公开 Ollama 条目，不适合作为公开安装默认值；安装包使用公开标准标签，并允许构建时覆盖。
- 当前工作区已有与周报、深读和标签有关的未提交修改；本计划不触碰这些业务文件。

## 工作范围
- 新增 macOS 安装器运行脚本、DMG 构建脚本和发布排除清单。
- 新增面向最终用户的安装与启动指南。
- 调整启动器，使项目安装到用户 Application Support 后仍能从 `~/Applications/ScienceMonitor` 启动。
- 增加无网络、无宿主安装副作用的安装器和构建器测试。
- 更新 README 与治理记录。

## 非目标
- 本轮不制作 Windows MSI/EXE 或 Linux deb/rpm。
- 本轮不申请 Apple Developer ID、不做代码签名或 notarization；构建器保留签名身份入口。
- 测试阶段不实际安装 Ollama、不拉取大模型、不覆盖本机现有安装。
- 不发布 GitHub Release、不提交、不打 tag。

## 进度
- [x] 核对现有部署、启动器、provider 与治理边界
- [x] 实现 macOS 一键安装流程和 DMG 构建流程
- [x] 增加安装器定向测试与用户教程
- [x] 生成本地安装介质并执行适用 gate
- [x] 补齐结果、归档计划并恢复 Governance Board 无活跃计划状态

## 计划中的工作
- 先固定安装目录、分发内容和可覆盖参数。
- 用 shell 实现可重复运行的用户级安装，不修改系统 Python。
- 让现有控制面板 applet 能定位安装后的项目目录。
- 用 fake 工具测试下载、环境初始化、模型拉取和失败传播。
- 构建实际 DMG，检查内容清单与隐私排除项，再运行项目 gate。

## 具体步骤
1. 新建 `scripts/installer/macos/`，实现安装状态日志、Python 3.12 准备、Ollama 安装/启动、模型拉取、应用入口生成和安装后自检。
2. 新建 `scripts/build_macos_installer.sh`，从受控文件清单生成 payload、快速指南和 DMG；排除 `.git`、`.venv`、运行态目录、私人覆盖、测试缓存和本机 applet。
3. 更新 launcher 的项目根目录解析，使源码目录与安装目录两种布局都可用。
4. 新增 `tests/test_macos_installer.py`，使用临时目录和 fake 命令验证正常、重复安装与失败路径。
5. 更新 README 和安装指南，说明系统要求、磁盘/模型成本、首次启动和卸载边界。
6. 运行定向测试、全量测试、doctor consistency、默认 harness、`git diff --check`，并生成、挂载验证本地 DMG。

## 发现与意外
- 根目录两个 `.app` 是本机生成且被 `.gitignore` 排除，不能作为仓库分发源；构建时应从已提交的 AppleScript 源码重新生成。
- 当前公开 README 写到根目录 applet，但 applet 与 `scripts/launchers/*.sh` 的相对位置并不构成可分发布局；安装器需要显式生成稳定布局。
- 联网搜索未找到当前开发机模型的公开 Ollama 条目，公开安装默认值不能直接沿用开发机配置。
- 首次挂载检查发现 `.obsidian/` 与 `开发人工归档/` 仍进入 payload；补充排除并重建后，两者及全部运行态/私人路径覆盖均不再出现。
- 当前 macOS 已提示 `hdiutil create` 弃用；构建器改为优先使用 `diskutil image create from`，旧系统回退到 `hdiutil`。

## 决策记录
- 首版只交付 macOS DMG，因为当前开发机和现有 applet 均为 macOS，可完成真实构建验证；其他平台后续单独规划。
- 使用用户级目录安装，避免管理员权限和系统 Python 污染：程序放在 `~/Library/Application Support/ScienceMonitor/app`，入口放在 `~/Applications/ScienceMonitor`。
- Python 通过官方 uv 安装器准备独立 3.12 运行时，再调用项目既有 bootstrap；Ollama 只从官方地址下载。
- 公共默认模型使用 `qwen3:8b`，构建者可通过 `SCIENCEMONITOR_INSTALL_MODEL` 覆盖。

## 结果与复盘
- 已形成可重复构建的 macOS DMG 分发链路。安装器在用户目录部署源码，复用兼容 Python 或通过固定版本、校验过 SHA-256 的 uv 准备 Python 3.12，再执行项目 bootstrap。
- Ollama 已覆盖“服务已运行 / app 已安装但未运行 / 完全未安装”三种路径；缺失时从官方地址下载到 `~/Applications`，随后通过本地 API 拉取模型。
- 安装副本的 provider 和模型会同时写入 `PROJECT_CONFIG.md` 同步块与 `config/analysis.json`。启动/关闭 applet 从 `.project-root` 定位安装副本，并自动打开首次使用说明。
- 最终开发快照产物为 `dist/ScienceMonitor-2.2.1-dev-20261204-macOS.dmg`，大小约 1.3 MB，SHA-256 为 `3e30d6333ce32936752651fceb7b34497406a632de25f5f61fda691ea856e83e`。模型、Python 与 Chromium 在目标机安装时按需下载。
- 本轮未做 Developer ID 签名、notarization、GitHub Release、提交或 tag；正式公开分发前仍需签名/notarization 和 release checklist。

## 验证
- `./.venv/bin/python -m pytest -q tests/test_local_scripts.py tests/test_launchers.py tests/test_macos_installer.py`
- `./.venv/bin/python -m pytest -q`
- `./scripts/run_science_monitor.sh doctor --consistency-only`
- `./scripts/run_science_monitor.sh harness-check --profile default`
- `git diff --check`
- `./scripts/build_macos_installer.sh`
- 定向安装器/启动器测试：14 passed；追加构建器修订后相关测试 9 passed、最终安装器测试 6 passed。
- 全量测试：675 passed，61 warnings。
- `doctor --consistency-only`：全部检查 ok，无 warnings。
- `harness-check --profile default`：overall=ok，Golden 3/3，harness audit 10/10。
- DMG：`hdiutil verify` 校验有效；只读挂载后入口和 payload 完整，排除项检查通过。
