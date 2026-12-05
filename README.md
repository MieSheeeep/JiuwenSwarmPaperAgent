# Sci Agent

输入一句研究主题，生成一份可追溯到 arXiv 文献、实验代码和测量结果的论文。流程包含三部分。

1. **Researcher** 将主题扩展为 2–3 组检索词，从 arXiv Atom API 获取并去重论文摘要。输出文献对比矩阵、研究空白、候选构思和选定提案。
2. **Experimenter** 根据提案生成自包含 Python 实验，在独立子进程中执行。每个版本可自动修复两次。利用 v1 的失败分析提出 v2，在同一协议下比较主指标，并保留源码、运行记录和 Diff。
3. **Writer & Reviewer** 根据获选结果和可核对的引用键撰写七个章节，直接嵌入实测表和图。审稿请求使用独立上下文，按 Novelty、Soundness、Experimental Rigor 和 Clarity 打分后定向修改终稿。

## 快速开始

使用 Python 3.11 或更新版本。完整科学计算依赖和测试工具可从下方安装。离线演练仅需标准库，环境中有 Matplotlib 时用它绘图。

~~~powershell
python -m pip install -r requirements.txt
python -m sci_agent doctor
python -m sci_agent run --topic "Adaptive Context Compression for Long-Horizon LLM Agents" --mode offline --output runs/open_topic_verify
python -m sci_agent web --runs-dir runs --port 8765
~~~

控制台监听本机 8765 端口。输入研究主题和运行模式后，可通过四个标签查看文献、研究方案、实验进化及论文审稿。

## 真实文献检索和模型生成

~~~powershell
$env:OPENAI_API_KEY = "<your key>"
$env:MODEL_NAME = "<your model>"
python -m sci_agent run --topic "Context Compression for Long-Horizon Tool-Using Agents" --mode live --output runs/my_paper
~~~

支持 `API_KEY`、`DEEPSEEK_API_KEY` 和 `OPENAI_API_KEY`，按此顺序选用。可设置 `API_BASE_URL` 指定 OpenAI 兼容服务的 API 根路径，例如 `https://api.openai.com/v1`。仅使用 `DEEPSEEK_API_KEY` 时默认选择 DeepSeek API 和 `deepseek-chat`。调用日志保存阶段、耗时和服务返回的用量。

- `--mode live` 默认通过真实 arXiv 检索，再调用配置的模型设计实验和撰稿。检索错误会记录在 `run_summary.json` 中。
- `--mode offline` 使用注明来源的随附真实文献和确定性后端。实验是受主题词和主题种子驱动的合成排序代理，适合验证流水线和审稿修订。
- `--mode offline --live-arxiv` 使用真实 arXiv 检索和离线生成，无需模型 Key。可用 `--literature-file path/to/papers.json` 或 Atom XML 注入已有文献。
- 每次运行指定新输出目录。用 `--timeout` 调整子进程和模型请求的超时秒数。

Live 模式会执行模型生成的本地 Python 程序。运行目录、环境变量和超时由执行器管理，子进程使用当前用户的操作系统权限。

## 运行产物

| 产物 | 内容 |
| --- | --- |
| `literature/papers.json`、`literature/search.json` | arXiv 记录、查询词和来源 |
| `literature/review_matrix.json`、`proposal.json` | 方法对比、研究空白、候选构思和提案 |
| `scripts/exp_v1.py`、`scripts/exp_v2.py`、`executions/` | 可重跑的实验程序、每次尝试的产物与日志 |
| `evolution_tree.json`、`results.json`、`figures/` | 版本谱系、代码 Diff、指标对比与获选证据 |
| `paper.md`、`paper.tex`、`references.bib` | 论文终稿、双栏 LaTeX 和文献表 |
| `review/` | 草稿、独立审稿和修订 Diff |

在输出目录编辑或编译 `paper.tex`。LaTeX 使用双栏 `article`，BibTeX 文献库与图表采用相对路径。含中文的稿件可用 XeLaTeX 和 `ctex` 编译。

~~~powershell
python -m pytest -v --tb=short
~~~

模块与产物契约见 [架构文档](docs/ARCHITECTURE.md)。
