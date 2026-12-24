# ScienceMonitor

Space Physics 文献监测、单篇总结、深度解读与周报生成工具。

项目默认采用“本地代码仓库 + 独立输出仓库”的结构：
- 当前仓库 `ScienceMonitor`：代码、配置、测试、虚拟环境、数据库、日志
- 输出目录：Obsidian 使用的周报、单篇总结、深读、索引、个人工作区
- 当前公开默认输出位置：`out/`。如需在本机接入私人 Obsidian vault，请复制 [config/local.paths.example.json](config/local.paths.example.json) 为 `config/local.paths.json` 并修改其中的 `output_root`；该本地文件不会上传 GitHub。

## v3.1.0 开发基线

从 `main` 开始后续开发。运行 `./scripts/run_science_monitor.sh --version` 核对版本，升级后请重启操作面板。

默认启用 `local_ollama_only`。单篇总结、周报与深读只使用本机已安装的 Ollama 模型。当前配置开启 `article_summaries.grounded_brief`。单篇笔记和周报「各期刊主题汇总」下的「逐篇速览」依次回答科学问题、数据、方法、结果和结论。有全文时检索正文细节，只有摘要时标明材料边界。程序对缺项重新取证，无法确认的细节仅在相应栏目说明。关闭此项后恢复原流程，符合条件的全文继续使用 V10。

升级后可在面板打开「周报」，取消「先更新再生成」，保留原来的日期和统计窗口，点击「开始生成周报」。即使勾选「跳过已生成总结」，旧版自动分析记录也会按新要求重新核验。首次处理长文会增加模型请求，以后可复用通过验证的笔记和分块。

周报显示实际纳入综合的篇数和窗口总数。引句能够定位只说明可以回查原文。仍有疑问的笔记会列出待核原因，保留链接和词云标签，排除在综合、推荐及期刊分析之外。没有合格笔记时跳过综合，只有一篇时不判断共同主题。详见[周报复核规则](docs/workflow_specs/report_review_rules.md)。

公开仓库提供运行程序、模板及配套测试。本机试验资料和私人输出单独保存。正式发布仍需独立科学复核及真实固定案例验收。

## 文件操作边界

- 项目源码、配置、测试、日志和数据目录都在当前仓库内管理。
- 文献总结、深度解读、周报、索引和个人工作区写入 `output_root`，默认是 `out/`，也可以通过 `config/local.paths.json` 或环境变量改到私人 Obsidian vault。
- 程序默认不会删除 `output_root` 下的文件；即使内部存在去重或迁移逻辑，也会在默认配置下保留原文件。
- 如果你明确希望允许程序删除 `output_root` 下的文件，需要在 [PROJECT_CONFIG.md](PROJECT_CONFIG.md) 的 `config/runtime.json` 同步块里把 `safety.allow_output_deletions` 改成 `true`。这一步视为用户审核。
- `config/analysis.json` 里的 `codex_local.sandbox` 只控制 Codex 子进程可访问范围，不等于项目自身对输出目录的文件保护策略。

## 功能概览

- 监控多个 Space Physics 相关期刊与高影响力观察哨期刊
- 抓取标题、摘要、DOI、发表日期等元数据
- 生成单篇文献总结、深度解读和周报
- 支持 `codex_local`、`openai_api`、`openrouter_api`、`ollama_api` 四种自动分析后端
- 支持 `chatgpt_web_manual` 人工中转工作流
- 支持 Obsidian wiki link、article index 和双向链接
- 支持 PDF 工具链自检与项目环境自检

## 目录结构

```text
ScienceMonitor/
├── evals/                    # golden eval 与真实论文集成评测
├── PROJECT_CONFIG.md         # 根目录配置面板，推荐的日常配置入口
├── README.md
├── config/                   # 机器可读配置与运行时模板
│   └── templates/            # 程序运行时直接消费的模板资产
├── data/                     # SQLite、LLM cache 等运行态数据
├── docs/                     # 规则、说明文档与执行计划
├── log/                      # 审计日志、LLM 临时文件
├── scripts/                  # 环境初始化、运行脚本
├── src/                      # 主代码
├── tests/                    # 自动化测试
├── science_monitor.py        # 主入口
└── scripts/requirements/requirements-local.txt
```

## 运行环境

推荐环境：
- macOS 或 Linux
- Python `3.10–3.12`，推荐 `3.12`（当前配置面板依赖 `cgi`，不支持 Python 3.13+）
- 可联网
- 可写本地磁盘

可选环境：
- 本地 `codex` CLI：只有使用 `codex_local` 时才需要
- OpenAI 兼容 API：如果使用 `openai_api`
- OpenRouter 或兼容聚合 API：如果使用 `openrouter_api`
- Ollama 本地服务：如果使用 `ollama_api`
- ChatGPT 网页：如果使用人工中转工作流
- Homebrew 和 Poppler 均不是必需依赖；项目通过本地 Python 包装器提供 PDF 工具

源码开发仍采用虚拟环境 + `scripts/requirements/requirements-local.txt`，没有改为 `pyproject.toml` 包发布。面向普通用户已提供 macOS DMG 构建流程，安装器会把同一份源码部署到用户目录并建立独立运行环境。

项目不依赖 Codex desktop 或 Codex app 本身。

- 如果选择 `openai_api`、`openrouter_api` 或 `ollama_api`，只要对应服务可用，就可以脱离 Codex 环境运行
- 只有 `codex_local` provider 才依赖本地 `codex` CLI
- `chatgpt_web_manual` 更适合作为独立人工中转工作流使用，而不是常规自动 provider

## 依赖包

Python 依赖在 [scripts/requirements/requirements-local.txt](scripts/requirements/requirements-local.txt)：
- `pypdf`
- `pdfplumber`
- `pymupdf`
- `reportlab`

PDF 命令行工具优先使用：
- `pdftotext`
- `pdfinfo`
- `pdftoppm`

[scripts/bootstrap_local_env.sh](scripts/bootstrap_local_env.sh) 会在 `.venv/bin/` 中生成这三个命令的 Python 包装器，不调用 Homebrew，也不修改系统 PDF 工具。

## macOS 一键安装包

普通用户可以使用维护者构建的 `ScienceMonitor-<版本>-macOS.dmg`：

1. 打开 DMG，双击 `安装 ScienceMonitor.command`。
2. 等待安装器准备 Python 3.12 环境、安装并启动 Ollama、下载默认模型并完成自检。
3. 按自动打开的首次使用说明，双击 `~/Applications/ScienceMonitor/启动 ScienceMonitor.app`。

默认公共安装模型是 `qwen3:8b`，构建者可覆盖。模型通常有数 GB；首次安装需要联网并预留充足磁盘空间。当前 DMG 未默认签名或 notarize，macOS 拦截时可在 Finder 中按住 Control 点击安装脚本并选择“打开”。详细说明见 [macOS 安装包首次使用指南](docs/user_guides/macos_installer_quick_start.md)。

维护者在 macOS 上构建：

```bash
./scripts/build_macos_installer.sh --version 3.1.0
```

产物写到 `dist/`，且不会包含 `.git`、`.venv`、`data/`、`log/`、`tmp/`、`out/`、私人路径覆盖或本机生成的 applet。需要换默认模型时：

```bash
SCIENCEMONITOR_INSTALL_MODEL=qwen3:4b ./scripts/build_macos_installer.sh --version 3.1.0
```

首版覆盖 Apple Silicon 与 Intel Mac。Windows 安装包和 Linux 软件包尚未包含在本版。

## 源码部署步骤

### 1. 获取项目

如果你是从 GitHub 部署到新电脑，常见方式如下：

```bash
git clone <your-repo-url> ScienceMonitor
cd ScienceMonitor
```

如果是直接复制当前目录到新电脑，也可以，只要保留完整目录结构即可。

### 2. 初始化项目环境

推荐直接运行：

```bash
./scripts/bootstrap_local_env.sh
```

脚本按以下顺序选择 Python：显式 `PYTHON` → 项目内 `data/runtime/python312/bin/python3` → 已有 `.venv/bin/python` → 兼容的 `python3`。仅接受 Python 3.10–3.12；本机已准备项目内 Python 3.12 副本。

首次部署若没有兼容解释器，应先准备 Python 3.12，再显式指定：

```bash
PYTHON=/absolute/path/to/python3.12 ./scripts/bootstrap_local_env.sh
```

这个脚本会：
- 创建 `.venv`，或复用已有的有效环境；损坏的旧环境需先改名备份
- 仅在项目 `.venv` 中升级 pip 并安装锁定依赖
- 生成项目 PDF 包装器
- 将 pip 缓存写入 `tmp/pip-cache`，将 Chromium 安装到 `tmp/playwright-browsers`
- 安装失败时返回非零状态，便于识别未完成的部署

运行入口会自动设置同一浏览器路径，因此可直接运行 `./scripts/run_science_monitor.sh harness-check --profile ui`。如显式设置 `PLAYWRIGHT_BROWSERS_PATH`，初始化和运行入口都保留该覆盖；使用自定义位置时，两次应设置相同值。直接调用 `.venv/bin/python` 做浏览器测试时，需要自行传入此变量。

`data/runtime/python312` 是本机运行态，不随 Git 分发。复制仓库到新电脑时，不应直接复用旧 `.venv`；应在新电脑重新初始化。脚本不会安装 Homebrew 或修改系统 Python。

### 3. 配置项目

日常推荐只改根目录的 [PROJECT_CONFIG.md](PROJECT_CONFIG.md)。

程序启动时会读取其中标记为 `## Sync:` 的 JSON 配置块，并同步到：
- [config/runtime.json](config/runtime.json)
- [config/analysis.json](config/analysis.json)
- [config/paths.json](config/paths.json)

常见需要改的项目：
- 默认调研时间范围
- 每个期刊的抓取上限
- 是否启用 LLM
- LLM provider 和模型
- 输出目录 `output_root`

公开仓库不要写入个人路径。本机私人输出目录使用：

```bash
cp config/local.paths.example.json config/local.paths.json
```

然后编辑 `config/local.paths.json`：

```json
{
  "output_root": "/absolute/path/to/your/Obsidian/ScienceMonitorOut"
}
```

程序解析优先级是：`SCIENCEMONITOR_OUTPUT_ROOT` 环境变量 > `config/local.paths.json` > `config/paths.json` > `out`。

默认文件保护规则：
- `output_root` 下的输出文件默认只写入和更新，不删除。
- 如需允许程序删除输出文件，需在 [PROJECT_CONFIG.md](PROJECT_CONFIG.md) 的 `config/runtime.json` 同步块里显式开启 `safety.allow_output_deletions=true`。

高级配置仍然直接编辑这些文件：
- [config/sources.json](config/sources.json)
- [config/topics.json](config/topics.json)
- [config/focus_tags.json](config/focus_tags.json)
- [config/templates/article_summary_template.md](config/templates/article_summary_template.md)
- [config/templates/daily_report_template.md](config/templates/daily_report_template.md)
- [config/templates/deep_reading_report_template.md](config/templates/deep_reading_report_template.md)

研究偏好和重点提醒不要直接改 JSON，改 [PROJECT_CONFIG.md](PROJECT_CONFIG.md) 里的 `## Sync: config/research_preferences.json` 段。

### 4. 配置 LLM 后端

当前默认配置是 `ollama_api`，模型为 `qwen3.8:27b-mxfp8`；`codex_local` 保留为可选后端。见 [config/analysis.json](config/analysis.json)。

可选自动模式：
- `codex_local`：调用本地 Codex
- `openai_api`：调用 OpenAI Responses API
- `openrouter_api`：调用 OpenRouter 或兼容聚合 API
- `ollama_api`：调用本机 Ollama，例如 `qwen3.8:27b-mxfp8`

人工中转模式：
- `chatgpt_web_manual`：生成人工中转请求包，由你在 ChatGPT 网页完成分析后再导回结果

说明：
- 单篇总结、周报和深度解读已不再支持规则法文本生成
- 规则逻辑仍保留在抓取、过滤、标签归一化、模板校验和一致性检查等护栏层

如果使用 `codex_local`：
- 确保本机已安装并可调用 `codex`
- 如有需要，在 `PROJECT_CONFIG.md` 中填写 `codex_local.executable`

如果使用 `openai_api`，推荐通过环境变量设置 key：

```bash
export SCIENCEMONITOR_OPENAI_API_KEY="YOUR_API_KEY"
```

详细说明见 [docs/user_guides/llm_analysis_readme.md](docs/user_guides/llm_analysis_readme.md)。
如果使用 `openrouter_api`，请在 `PROJECT_CONFIG.md` 或 `config/analysis.json` 中配置对应的 `model / base_url / api_key_env`。
如果使用 `ollama_api`，请确认 Ollama 已启动，并在 `PROJECT_CONFIG.md` 或 `config/analysis.json` 中配置 `ollama_api.model / ollama_api.base_url`。
如果使用 `chatgpt_web_manual`，工作流说明见 [docs/user_guides/chatgpt_web_manual_workflow.md](docs/user_guides/chatgpt_web_manual_workflow.md)。
如果你想整体理解当前项目的 harness 治理边界，见 [docs/user_guides/harness_governance_overview.md](docs/user_guides/harness_governance_overview.md)。

如果你的目标是“脱离 Codex 环境独立运行”，推荐直接用：

- `provider=openai_api`
- 正确的 `SCIENCEMONITOR_OPENAI_API_KEY`
- 可访问的 `openai_api.base_url`
- 已安装好的 Python 依赖和 PDF 工具链

如果目标是在本机完全离线运行 LLM 分析，可以使用：

- `provider=ollama_api`
- `ollama_api.model=qwen3.8:27b-mxfp8`
- 已启动的 Ollama 服务

如果你的目标是“尽量减少 Codex 与 API 消耗”，更推荐直接走人工中转工作流：

- 保持常规自动 provider 不变，或按需切到 `codex_local / openai_api / openrouter_api / ollama_api`
- 进入人工中转页面，或运行相关命令生成 `data/chatgpt_web_manual/requests/` 下的请求包
- 用 `manual-llm-import` 导入响应，再重新执行原命令

### 5. 运行自检

首次部署或迁移到新电脑后，先跑：

```bash
./scripts/run_science_monitor.sh doctor
```

它会检查：
- 当前解释器是不是项目 `.venv`
- `PATH` 是否优先命中 `.venv/bin`
- `pdftotext`、`pdfinfo`、`pdftoppm` 是否可用
- 当前 LLM provider 是什么
- `codex` 是否可用
- `openai_api` 的 key 是否就绪
- `openrouter_api` 的 key 是否就绪
- 输出目录是否存在

### 6. 开始运行

推荐统一使用：

```bash
./scripts/run_science_monitor.sh <command> ...
```

常用命令：

```bash
./scripts/run_science_monitor.sh sources
./scripts/run_science_monitor.sh doctor
./scripts/run_science_monitor.sh entropy-check
./scripts/run_science_monitor.sh harness-audit
./scripts/run_science_monitor.sh harness-optimize
./scripts/run_science_monitor.sh harness-check --profile default
./scripts/run_science_monitor.sh maintenance-check --auto-repair
./scripts/run_science_monitor.sh manual-llm-status
./scripts/run_science_monitor.sh config-ui
./scripts/run_science_monitor.sh update --date 2026-03-31 --days-back 7 --max-per-source 100
./scripts/run_science_monitor.sh summaries --date 2026-03-31 --window-days 7
./scripts/run_science_monitor.sh report --date 2026-03-31 --window-days 7
./scripts/run_science_monitor.sh daily --date 2026-03-31 --days-back 7 --max-per-source 100
./scripts/run_science_monitor.sh audit --date 2026-03-31 --window-days 7 --max-per-source 100
./scripts/run_science_monitor.sh deep-read --doi 10.xxxx/xxxxx --pdf /path/to/paper.pdf
./scripts/run_science_monitor.sh tag-candidates --min-count 2 --limit 50
./scripts/run_science_monitor.sh real-eval --case-ids 2024_epp_superstorm_it_diff
./scripts/run_science_monitor.sh index
```

人工中转常用命令：

```bash
./scripts/run_science_monitor.sh manual-llm-status --pending-only
./scripts/run_science_monitor.sh manual-llm-import --request-id <request_id>
```

## 输出与路径

输出根目录默认由 [config/paths.json](config/paths.json) 中的 `output_root` 决定。本机私人路径可以用不会上传 GitHub 的 `config/local.paths.json` 覆盖。

默认输出结构：
- `research_reports/`：周报与 `latest.md`
- `auto/article_summaries/`：单篇总结
- `auto/deep_reads/`：深度解读
- `auto/deep_reads_pdf/`：深读关联 PDF
- `article_index/`：Obsidian 文章索引
- `my_work/`：个人工作知识库

运行态数据默认仍保留在当前仓库：
- [data](data)
- [log](log)

如果你想把运行态也迁走，可以用环境变量：

```bash
export SCIENCEMONITOR_STATE_ROOT="$HOME/Library/Application Support/ScienceMonitor"
export SCIENCEMONITOR_DATA_ROOT="$HOME/Library/Application Support/ScienceMonitor/data"
export SCIENCEMONITOR_LOG_ROOT="$HOME/Library/Application Support/ScienceMonitor/log"
```

## 根目录配置面板

[PROJECT_CONFIG.md](PROJECT_CONFIG.md) 是推荐的配置入口。

它的定位是：
- 人类可读
- 适合日常改默认参数
- 适合在不同电脑上迁移时快速核对环境与路径

它当前会同步三类配置：
- `config/runtime.json`
- `config/analysis.json`
- `config/paths.json`

你也可以直接打开本地配置界面：

```bash
./scripts/run_science_monitor.sh config-ui
```

源码开发目录若已生成本地 applet，也可以双击根目录里的 `启动操作面板.app` / `关闭操作面板.app`。通过 DMG 安装时，入口位于 `~/Applications/ScienceMonitor/启动 ScienceMonitor.app` 和 `关闭 ScienceMonitor.app`。

这个界面适合调整：
- 默认时间窗口
- 每个来源抓取上限
- 周报生成参数
- 深度解读任务参数
- 缺少 PDF 时是否自动搜索全文
- `codex_local / openai_api / openrouter_api / ollama_api`
- 对应模型、超时和本机私有输出路径等

注意：
- 这个文件里的 `## Sync:` JSON 代码块必须保持合法 JSON
- 程序启动时会把其中内容写回对应的 `config/*.json`
- 关闭浏览器页签不会自动关闭后台控制面板服务；可以用页面里的“关闭面板服务”按钮，或双击 `关闭操作面板.app`
- 如果你直接改了 `config/*.json`，而没有同步更新这个文件，后续启动时会被这里覆盖

## 程序运行逻辑

当前主流程是：
1. 抓取窗口期内文献
2. 生成单篇总结
3. 修复 Obsidian 链接并同步 `article_index`
4. 基于单篇总结生成周报

因此周报不应该早于单篇总结完成。

新增的深度解读流程是：
1. 优先读取你提供的 PDF
2. 如果没有提供 PDF，且配置允许，则按 DOI/题目做简单网页搜索
3. 如果拿到了 PDF 或可判定的全文页面，则调用当前 LLM provider 生成深度解读
4. 如果没拿到可用全文，则明确返回失败并提示提供 PDF

单篇总结与周报在无 PDF 场景下的策略是：
1. 优先复用全文缓存、读取本地 PDF 或出版社网页正文。
2. 缺正文时下载已发现的 PDF，再通过 OpenAlex / Semantic Scholar 按 DOI 找公开版本，通过 arXiv 严格匹配题目找预印本。
3. 校验论文身份和正文结构后，保存到项目 `data/article_source_cache/`、`data/fulltext_pdfs/`；公开副本可能是预印本或作者稿，应核对来源 URL 和版本。
4. 面板的周报任务及命令行 `daily`、`report` 会自动匹配下载目录的论文，并为缺失全文的论文尝试日常 Chrome 或 Wiley 授权接口。24 个监测期刊都有受信任域配置，实际下载受许可和网站行为影响。普通单篇任务和 `fulltext` 不启动 Chrome。
5. 无合格全文时使用可用摘要并保留 `#信息来源/仅摘要`。已有摘要笔记沿用「尝试升级摘要总结」设置。请求记录在 `data/fulltext_attempts/`。

### 周报任务控制

在周报页开始生成后，顶部可点「暂停」「继续」「停止」。暂停和停止会等当前请求或写入安全结束。暂停期间请保持面板服务运行，继续会沿用原任务。停止后保留已写好的笔记和来源缓存，不发布这轮未写完的周报。进入周报写入和索引同步阶段后，按钮暂时不可用。停止后可重新启动任务并勾选「跳过已生成总结」。

抓取和更新默认对每个期刊源取最多 100 条候选，再按范围筛选。面板「每源抓取上限」及命令行 `--max-per-source` 可单独覆盖。达到上限时仍可能漏收。

### 日常 Chrome 与 PDF

1. 在日常 Chrome 的常用个人资料里完成机构登录，保持登录。多份个人资料并存时，先切到已授权的那一份。程序不会接管已打开的标签页、读取 Cookie、开启调试端口或修改旧版专用资料。
2. 在面板点「开始生成周报」。默认方式会让 Chrome 访问文章提供的可信 PDF 链接。部分站点仅显示阅读器，需要手动保存。自动访问按论文去重，每篇等待下载最多 15 秒，使用助手时最多 20 秒。整轮补取预算 6 分钟。
3. 周报页的「手动补齐全文」只列仍需授权、确认版本或保存文件的论文。AGU 论文点「打开 PDF」进入 Wiley 阅读器，用已登录的个人资料逐篇保存。点标题可到文章页重新登录或选择下载。也可以点「打开全部待补文章页」，在日常 Chrome 中按清单打开尚未匹配的文章。限流和冷却等暂时性故障见主机诊断。
4. 下载目录默认为 `~/Downloads`。如在 Chrome 改过下载位置，给启动程序设置 `SCIENCEMONITOR_CHROME_DOWNLOADS`。普通目录的历史文件按文件名中的标题或 DOI 尾部筛选。JSWSC 也会初筛 swsc 加六位投稿编号的文件，仍需核对首页 DOI、标题与正文。文件名自由的 PDF 请放入下载目录的 `ScienceMonitor` 子文件夹。只检查当前层的非链接 PDF。自动匹配仍要通过论文身份、页面完整性、正文质量及大小限制，原文件保留。遇到多个版本请把其余副本移出匹配范围。
5. 保持周报页打开。任务结束后，面板约每 3 秒检查一次下载变化，包括此时新保存的任意文件名 PDF。匹配成功后写入本地来源缓存并从清单移除，校验失败或存在多个版本时仍会保留条目。切换到其他功能或关闭面板后，旧文件按第 4 步的规则查找。
6. 下载匹配只更新来源缓存。点「补齐并重新生成周报」会复用已匹配的全文。也可直接多选本期其他 PDF，每份最多 25 MiB、80 页，每次最多 200 份、合计 500 MiB。每篇只选一个版本。文件必须能唯一匹配原窗口中已入库且符合范围的论文，通过身份、完整性及正文质量校验。校验未通过时请按提示更换文件。
7. 重建使用原日期和统计窗口，不重新抓取期刊。程序仅重新解读补齐的论文，其他条目复用已有笔记并复查综合资格。成功后更新对应日期周报、最新版和索引。科学复核未通过的笔记仍列为待复核。若全文解读未完成，可不选文件再次点重建，使用已缓存的全文重试。面板重启后会尝试恢复当前输出目录最近生成的周报清单。

#### 可选的 Chrome 助手

默认方式无需安装扩展。需要在日常 Chrome 里识别网页按钮时，可以按 [Chrome 的本地扩展加载说明](https://developer.chrome.com/docs/extensions/get-started/tutorial/hello-world) 加载 [chrome_helper](src/sciencemonitor/ui_assets/chrome_helper) 文件夹。在本地控制台刷新一次，确认显示「PDF 助手已连接」，手动点击「开始生成周报」并保持面板打开。升级扩展后需要在扩展管理页重载。

助手使用下载和脚本权限，响应本机控制台发起的当前任务。它用 [Chrome 下载接口](https://developer.chrome.com/docs/extensions/reference/api/downloads) 保存可直接下载的文件。对没有直链的受支持站点，助手只在新建的论文标签页核对 DOI 和可见按钮。验证码、机构登录和付费操作由用户完成。命令行不依赖助手。

#### Wiley / AGU 授权接口

- 先向图书馆核实适用的协议、订阅和网络范围，以及本机分析和保存条件。按 [Wiley 官方 TDM 说明](https://onlinelibrary.wiley.com/library-info/resources/text-and-datamining) 获取授权。浏览器登录不会生成 API 令牌。
- **macOS 设置**  获准后双击 [configure_wiley_tdm.command](scripts/configure_wiley_tdm.command)。看到系统的密码提示时连续两次粘贴同一枚 UUID 令牌，每次按回车。输入不回显。设置程序只新增条目。更新或移除时，在「钥匙串访问」中查找 `ScienceMonitor Wiley TDM`，账号为 `weekly-report`。刷新周报页即可看到条目是否存在，实际权限以每篇请求为准。
- **命令行与其他平台**  启动进程显式设置的 `SCIENCEMONITOR_WILEY_TDM_TOKEN` 优先，设为空字符串会禁用该进程的 TDM 授权。未设置时仅 macOS 尝试钥匙串。更改环境变量后需重启面板。请勿把令牌写入仓库、文档、命令行参数或地址栏。
- **全文权限**  对 AGU 文章，Crossref 标记为有效的 CC BY 或 CC0 正式版本可走普通下载。订阅文章通过 Wiley TDM 获取。[Wiley 客户端说明](https://pypi.org/project/wiley-tdm/#access-is-ip-address-based-only)指出，接口按机构登记的出口 IP 判断访问权限。仅在浏览器通过机构单点登录，仍可能无法通过 API 取到订阅正文。
- **失败处理**  程序只在初次请求向 `api.wiley.com` 发送令牌，后续仅允许 Wiley 的 HTTPS 重定向。单进程间隔至少 10 秒，同一凭据请避免并行运行。单篇 403 优先核对机构网络和订阅，404 核对 DOI 和权限。凭据被明确拒绝或触发限流时暂停本轮接口请求。缺少全文时保留可用摘要和人工入口。

周报信息按窗口统计全文、仅摘要和缺失。抓取上限作用于每个期刊筛选前的返回记录，达到上限并不表示该期刊只收录这些论文。使用现有库重建时，报告会说明没有执行新抓取。「已生成，待复核」保留笔记链接和原因。词云取自所有已生成笔记中的有效标签，综合、推荐和期刊分析只参考可用总结。

只补取来源、不调用模型、不修改输出笔记：

```bash
./scripts/run_science_monitor.sh fulltext --date 2026-11-11 --window-days 7
./scripts/run_science_monitor.sh fulltext --doi 10.1029/2026JA035601 --retry
```

`--doi` 可重复指定；`--retry` 跳过失败冷却，成功全文缓存仍会复用。命令打印逐篇状态，仍有未获取全文的条目时退出码为1。补取之后，下一次总结/周报运行才会更新摘要级笔记；本命令本身不会写 Obsidian 输出。

新增开放版本检索每篇最多尝试6个候选页面/PDF，单请求超时至多8秒，按40秒预算停止发起新请求；它不包含前面的 Crossref 元数据和出版社页面阶段。文件限制沿用25MB下载上限，自动 PDF 最多80页；扫描件或身份不匹配的文档不会标成全文。403、限流或无公开副本仍可能需要你提供有权限下载的 PDF。深读仍可用 `deep-read --pdf`；单篇总结会复用深读写入的全文缓存。

常用命令示例：

```bash
./scripts/run_science_monitor.sh deep-read --doi 10.1029/2025JA034650
./scripts/run_science_monitor.sh deep-read --doi 10.1029/2025JA034650 --pdf /absolute/path/to/paper.pdf
./scripts/run_science_monitor.sh deep-read --title "Example Paper Title" --pdf /absolute/path/to/paper.pdf
```

说明：
- `weekly_report_enabled` 目前是兼容保留字段；现有 UI 会固定保持开启，不建议再把它当作日常控制开关
- 周报和深度解读是否可用，当前由分析后端 `provider` 决定；不再使用旧的 `report.enabled`、`deep_reads.enabled` 这类开关
- 推理强度由 `config/analysis.json` 中 `article_summaries / report / deep_reads.reasoning_effort` 控制

## 测试

运行全部测试：

```bash
./.venv/bin/python -m pytest -q
```

运行 golden eval：

```bash
./scripts/run_science_monitor.sh golden-eval
```

运行统一 harness gate：

```bash
./scripts/run_science_monitor.sh harness-check --profile smoke
./scripts/run_science_monitor.sh harness-check --profile default
./scripts/run_science_monitor.sh harness-check --profile output
./scripts/run_science_monitor.sh harness-check --profile ui
./scripts/run_science_monitor.sh harness-check --profile release --include-real-eval --real-case-ids 2023_sw_resnet_tmd
```

运行代码维护治理：

```bash
./scripts/run_science_monitor.sh entropy-check
./scripts/run_science_monitor.sh maintenance-check
./scripts/run_science_monitor.sh maintenance-check --auto-repair
```

运行真实论文集成评测：

```bash
./scripts/run_science_monitor.sh real-eval
./scripts/run_science_monitor.sh real-eval --case-ids 2023_sw_resnet_tmd,2026_jgr_polar_convection_mohe
./scripts/run_science_monitor.sh real-eval --case-ids 2026_jgr_polar_convection_mohe --include-deep-read
./scripts/run_science_monitor.sh real-eval --check-fixtures
./scripts/run_science_monitor.sh real-eval --update-fixtures
```

说明：

- `golden-eval` 负责固定样例回归
- `real-eval` 负责真实论文集成评测
- `real-eval --check-fixtures` 会把当前真实案例输出和已认可基线比较
- `real-eval --update-fixtures` 只在你确认“新输出更正确”时使用
- `harness-audit` 负责监督当前 harness 是否仍覆盖了现有工作流的关键风险点
- `harness-optimize` 负责按审计结论做低风险、确定性的治理修补，再重新审计
- `harness-check --profile default` 是本地和 CI 的日常 gate，会跑资源预检、pytest、关键治理检查和 golden eval
- `harness-check --profile output` 才扫描当前有效 `output_root`，适合本机输出库维护
- `harness-check --profile ui` 跑配置面板结构、功能和视觉审查
- `maintenance-check` 是代码维护 gate，负责“审核 -> 资源/熵预检 -> 测试 -> 再审核”
- `entropy-check` 负责代码熵预算，不检查业务输出正确性

## 相关文档

- [PROJECT_CONFIG.md](PROJECT_CONFIG.md)
- [docs/README.md](docs/README.md)
- [docs/user_guides/llm_analysis_readme.md](docs/user_guides/llm_analysis_readme.md)
- [docs/user_guides/eval_governance_runbook.md](docs/user_guides/eval_governance_runbook.md)
- [docs/user_guides/maintenance_governance_runbook.md](docs/user_guides/maintenance_governance_runbook.md)
- [config/research_preferences.json](config/research_preferences.json)
- [config/maintenance_budget.json](config/maintenance_budget.json)
- [docs/workflow_specs/source_of_truth_matrix.md](docs/workflow_specs/source_of_truth_matrix.md)

## 迁移到其他电脑时建议优先检查

1. `./scripts/bootstrap_local_env.sh` 是否成功创建 `.venv`
2. `./scripts/run_science_monitor.sh doctor` 是否无告警
3. `config/local.paths.json` 或 [PROJECT_CONFIG.md](PROJECT_CONFIG.md) 里的 `output_root` 是否指向正确的输出仓库
4. LLM provider 是否符合新电脑环境
5. PDF 工具是否能正常用
- Harness 审计：`./scripts/run_science_monitor.sh harness-audit`
- Harness 优化：`./scripts/run_science_monitor.sh harness-optimize`


## 周报可靠性与诊断

本机 Ollama 的五项简报默认会校对英文原题和译名，并从原文复读科学问题、数据、方法、结果和结论。遇到术语、条件、数据来源或跨栏目重复等问题，程序会在当前任务中重新选句核实。只有摘要的文章保留来源说明。引用和自动判读无法保证所有语义都准确。

正常点击“开始生成周报”即可。保留“跳过已生成总结”时，旧版机器稿首次会自动升级，之后复用通过核验的现有稿。面板显示复读与五项齐全篇数，包含已通过检查的复用笔记。已有文件名、批注区和回链保持不变。用户改写过的正文或缺少生成凭据的手稿会保留，升级失败也会保留旧稿。

新周报结论绑定到单篇总结的原始片段，作者引用和链接由程序生成；旧响应中的组外 Paper 编号会使该主题回退。期刊分析按论文去重，统计名称为“窗口内文章数”。现有总结不足时直接说明，不用标签补造发现。

总结运行参数可分别控制复用和摘要升级：

```bash
./scripts/run_science_monitor.sh report --date 2026-11-16 --no-upgrade-abstract-summaries
./scripts/run_science_monitor.sh summaries --no-reuse-existing-summaries
```

默认值在 PROJECT_CONFIG.md 的 `summary_execution` 同步段。关闭升级只影响复用中的摘要笔记；关闭复用会重新走分析流程，有效分析缓存仍可命中。补取失败继续保留旧笔记。来源 API 的 429 遵守 Retry-After；403 先缓存具体 URL，连续同范围拒绝才短暂冷却，其他来源继续尝试。

每次 CLI/面板任务都有 run_id；事件写入有效 log_root 下的 `run_events/`，模型响应诊断在 `model_diagnostics/`。面板分别显示复用/新建/更新/失败、全文/仅摘要/未知，心跳不等于业务进展；样本不足时不提供虚构 ETA。

自动模型容量不足时，全部可用正文按区间分块，保留 `data/analysis_manifests/` 和 `data/analysis_chunks/` 以恢复失败块。这里只承诺已获取文本的输入覆盖，不把拿到 PDF 当作完整分析，也不声称模型一次同时看到了全部原文。输出达到长度限制时明确失败。
