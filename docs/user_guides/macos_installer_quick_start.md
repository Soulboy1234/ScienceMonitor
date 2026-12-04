# ScienceMonitor macOS 首次使用

## 1. 安装

1. 打开 `ScienceMonitor-<版本>-macOS.dmg`。
2. 双击 `安装 ScienceMonitor.command`。
3. 保持终端窗口打开。安装器会依次准备 Python 环境、安装并启动 Ollama、下载模型和执行自检。
4. 模型文件通常有数 GB，首次安装需要稳定网络；建议至少保留 12 GB 可用磁盘空间，默认 8B 模型建议 16 GB 或更多内存。

如果 macOS 拦截未签名脚本，请在 Finder 中按住 Control 点击安装脚本，选择“打开”。公开分发前建议由维护者完成 Developer ID 签名和 notarization。

## 2. 启动

安装完成后打开：

`~/Applications/ScienceMonitor/启动 ScienceMonitor.app`

控制面板会在默认浏览器打开。先在“模型设置”确认 Ollama 模型，再运行环境检查；之后可按界面提示抓取文献、生成单篇总结、周报或深度解读。

关闭网页标签不会停止后台面板。需要完全关闭时，双击：

`~/Applications/ScienceMonitor/关闭 ScienceMonitor.app`

## 3. 文件位置

- 程序与运行环境：`~/Library/Application Support/ScienceMonitor/app`
- 安装日志：`~/Library/Application Support/ScienceMonitor/install.log`
- 启动入口：`~/Applications/ScienceMonitor`
- 默认输出：程序目录中的 `out/`

如要接入 Obsidian，请在控制面板中把输出目录改为你的 vault 子目录。默认保护策略不会删除输出目录中的文件。

## 4. 常见问题

- Ollama 未启动：手动打开 `Ollama.app`，然后重新运行安装脚本。
- 模型下载中断：重新运行安装脚本；Ollama 会复用已下载的数据。
- 面板未打开：查看 `~/Library/Application Support/ScienceMonitorLauncher/config_ui_launcher.log`。
- 安装失败：查看 `~/Library/Application Support/ScienceMonitor/install.log`。

首版安装包支持 macOS（Apple Silicon 与 Intel）。Windows 和 Linux 安装包不在本版范围内。
