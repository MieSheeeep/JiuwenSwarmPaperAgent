# Sci Agent

## 一键启动网页客户端（Windows）

双击仓库根目录的 `start_client.bat`。脚本会自动选择 `.venv\Scripts\python.exe` 或系统 `python`，
启动本地服务，并在 2 秒后打开浏览器：

~~~text
http://127.0.0.1:8765
~~~

控制台提供五阶段进度、AI 思考日志、暂停并补充要求、断点续跑、任意阶段重复修改与 ZIP 打包下载。
API 与模型密钥保存在项目根目录 `.sci_agent_local.json`，已加入 `.gitignore`，不会写入运行产物。

## API Key 配置（请勿提交真实 Key）

真实 Key 禁止写入源码、README、`start_client.bat` 或任何会被 Git 跟踪的文件。

**方式一（推荐，网页端）：**

1. 双击仓库根目录的 `start_client.bat` 启动控制台。
2. 点击页面右上角「API 与模型设置」。
3. 填入 API Key、API Base URL 和模型名称，点击保存。
4. Key 只保存在项目根目录 `.sci_agent_local.json`；该文件已加入 `.gitignore`，不会进入 Git。

**方式二（命令行/环境变量，当前终端生效）：**

~~~powershell
$env:API_KEY = "<你的 Key>"
$env:API_BASE_URL = "https://api.deepseek.com/v1"   # 按服务商实际地址填写
$env:MODEL_NAME = "deepseek-chat"
~~~

也兼容 `DEEPSEEK_API_KEY`、`OPENAI_API_KEY`。可选视觉模型使用 `VISION_API_KEY`、
`VISION_API_BASE_URL`、`VISION_MODEL_NAME`。

验证配置：运行 `python -m sci_agent doctor`，`live_configured` 应显示为 `true`。
如果误把 `.sci_agent_local.json` 提交到 Git，请立即删除该提交中的文件并更换 Key。

这是 Sakana AI《The AI Scientist-v2》的四阶段渐进式树搜索（BFTS）轻量复现。原系统在 ICLR 2025 workshop 进行自动投稿评估。本项目使用本地串行搜索和下面的调度顺序。[原论文](https://arxiv.org/abs/2504.08066) · [官方实现](https://github.com/SakanaAI/AI-Scientist-v2) · [Workshop 实验](https://sakana.ai/ai-scientist-first-publication/)

## 快速开始

使用 Python 3.11 或更新版本。离线流程可使用标准库完成。科学计算与测试依赖列在 `requirements.txt` 中。

~~~powershell
python -m sci_agent doctor
python -m sci_agent run --topic "Adaptive Context Compression for Long-Horizon LLM Agents" --mode offline --output runs/aiscientist_v2_demo
python -m sci_agent web --runs-dir runs --port 8765
python -m pytest -v --tb=short
~~~

在本地控制台切换 Ideation、BFTS Tree、Paper & Figures 和 ICLR Review。树视图按实验子阶段显示父子分支，可以点击节点查看代码差异和实际指标。

## 在线运行

~~~powershell
$env:OPENAI_API_KEY = "<provider key>"
$env:MODEL_NAME = "<model>"
python -m sci_agent run --topic "Adaptive Context Compression for Long-Horizon LLM Agents" --mode live --output runs/my_paper --compile-pdf
~~~

- `--mode live` 调用 OpenAI 兼容 Chat Completions API 和 arXiv Atom API。可设置 `API_BASE_URL`，密钥优先顺序为 `API_KEY`、`DEEPSEEK_API_KEY`、`OPENAI_API_KEY`。仅配置 DeepSeek 密钥时默认使用 DeepSeek 和 `deepseek-chat`。
- `--mode offline` 使用随附的真实书目记录和确定性模型替身。实验在 Python 子进程中计算，由主题构建合成排序代理任务。
- `--live-arxiv` 可为离线流程启用真实检索，`--literature-file` 可用本地 JSON 或 Atom XML 作为文献来源。
- arXiv 检索按组组合关键词，零命中时自动放宽条件。`literature/search.json` 记录实际尝试的表达式。
- 真实检索会下载首轮排名前三的 PDF 到 `literature/pdfs/`。可在运行环境中安装 `PyMuPDF` 或 `pypdf`，为构思和新颖性反思提取约 3500 字符。证据范围见 `literature/papers.json` 的 `reading_scope`，下载或抽取失败时使用摘要。
- 在线运行可设置 `VISION_MODEL_NAME`，让支持图像输入的 OpenAI 兼容模型检查 PNG 图表。可用 `VISION_API_KEY` 和 `VISION_API_BASE_URL` 指定视觉服务，省略时沿用文本服务配置。视觉审查状态和发现写入 `review/review_v1.json` 的 `visual_review`。
- `--compile-pdf` 使用本地 `pdflatex`、`bibtex` 编译，并在失败时按日志尝试最多两次修复。默认导出 TeX 源文件，状态见 `pdf_status.json`。
- 用 `--stage-budgets path/to/budgets.json` 覆盖搜索预算，例如 `{"creative_research":{"max_steps":8,"num_drafts":3,"max_debug_depth":2}}`。
- 每次使用一个新的输出目录。`--timeout` 设置模型请求、实验和单次编译命令的超时秒数。

实验执行器按节点保存工作目录和日志。生成的 Python 使用当前进程的操作系统权限运行，工作目录和凭据剥离提供进程级隔离。

## Jiuwen Rails

`sci_agent` 复用 `upstream_jiuwen_rails/common/` 的上下文选择和版本记忆逻辑。
有兼容的 openJiuwen SDK 时，调用上游 `AgentRail` 钩子执行审计。图片消息由桥接层直接冻结校验。
无 SDK 时直接执行纯 Python 逻辑。两种路径均写入 `rail_trace.jsonl`，并在 `llm_calls.jsonl` 附上摘要。
`python -m sci_agent doctor` 报告 `jiuwen_rails` 和 `openjiuwen_sdk`。

## 产物

| 路径 | 内容 |
| --- | --- |
| `idea.json`、`literature/` | 三个候选、评分、新颖性反思、检索轮次和来源 |
| `bfts_tree.json`、`scripts/`、`executions/` | 四阶段、晋级路径、节点代码、Diff 和执行日志 |
| `results.json`、`figures/` | 获选结果、主对照图、消融图和树搜索图 |
| `paper.md`、`paper.tex`、`references.bib` | 匿名七章稿件和可追溯引用 |
| `review/` | 三视角初审、元审稿、可选视觉审查、修订 Diff 和独立复审 |
| `llm_calls.jsonl`、`run_summary.json` | 请求状态、在线用量和运行状态 |

详见[架构文档](docs/ARCHITECTURE.md)。
