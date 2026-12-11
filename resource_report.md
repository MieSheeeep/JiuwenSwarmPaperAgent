# 资源报告（resource_report）

- 对应版本：JiuwenSwarm `main` 分支（最新全量升级版）
- 数据来源：真实 DeepSeek 端到端运行账本（`runs/live-20261210-112231-aa1ced10/`、`runs/live_deepseek_06/`）、离线演示样本（`examples/demo_adaptive_context/`）与全量 `pytest` 实测结果

---

## 一、核心代码与测试规模

| 项目 | 统计值 |
|---|---|
| 核心代码（`sci_agent/`） | 23 个 Python 模块，共 6,335 行 |
| 阶段技能（`sci_skills/`） | 8 份结构化技能指令文档 |
| 自动化测试（`sci_tests/`） | 11 个测试文件，**95 项** 单元与端到端测试（全部通过，耗时约 42 秒） |
| 环境自检（`python -m sci_agent doctor`） | 退出码 `0`，`numpy` / `scipy` / `sklearn` / `matplotlib` / `pytest` / `xelatex` / `pdflatex` / `bibtex` 全部就绪 |

---

## 二、真实大模型端到端实跑资源账本

### 样本 1：中文含噪标签鲁棒学习（`live-20261210-112231-aa1ced10`）
| 项目 | 实测值 |
|---|---|
| 模型与模式 | DeepSeek (`deepseek-chat`) · `live` 模式 + `xelatex` 编译 |
| 预算预设与策略 | `standard`（22 节点上限）· `ucb_explore` |
| 检索与精读文献 | 三源联合（arXiv + OpenAlex 国际 + OpenAlex 中文）共 **113 篇**，审查录用 8 篇核心引文 |
| BFTS 树搜索结果 | 4 子阶段全部完成，Champion 节点 `n012`，实测准确率 **`0.6074 → 0.8748`（+26.7%）** |
| 实验图表与论文 | 3 张中文高清图（`comparison.png` / `ablation.png` / `search_tree.png`），**12 页中文 `paper.pdf`（598 KB，0 次 LaTeX 修复一次编过）** |
| 审稿闭环 | 初审三视角集成 + 第 1 轮精修 + 复审三视角集成 + 第 2 轮精修 |

### 样本 2：英文自适应上下文压缩（`live_deepseek_06`）
| 项目 | 实测值 |
|---|---|
| 模型与模式 | DeepSeek (`deepseek-chat`) · `live` 模式 + `pdflatex` 编译 |
| 文献与实验 | 29 篇真实 arXiv 文献 + 3 篇 PDF 精读、7 个真实实验脚本、3 张高清图 |
| 论文交付 | **10 页标准 ICLR 2025 `paper.pdf`**，0 断引、0 Markdown 语法泄露 |

---

## 三、三档预设与成本边界控制

系统在 `sci_agent/control.py` 中提供三档预设并支持 Web 控制台逐项微调，同时在 `ideation.py` 中对多源文献上下文做优先级裁剪（阶段 1 Token 消耗降低约 4–5 倍）：

| 预设档位 | BFTS 总节点上限（`2.1/2.2/2.3/2.4`） | 每源文献 / PDF 精读 | 单实验超时 | LLM 调用上限 | Token 总上限 |
|---|---|---|---|---|---|
| `quick`（快速验证） | 9（`3/2/2/2`） | 10 篇 / 3 篇（4000 字） | 90s | 60 次 | 80 万 |
| `standard`（标准默认） | 22（`5/5/8/4`） | 12 篇 / 8 篇（8000 字） | 180s | 120 次 | 200 万 |
| `deep`（深度广搜） | 30（`6/8/10/6`） | 18 篇 / 12 篇（12000 字） | 300s | 220 次 | 450 万 |

- **离线演练模式**：零费用、零网络依赖，适合无 Key 环境下的快速功能验收；
- **在线模式预算保护**：每次调用前均经 `OpenAICompatibleLLM._admit()` 检查调用次数与累计 Token，超限时立即抛出 `BudgetExceededError` 并记入 `llm_calls.jsonl`（`status="budget_exceeded"`）；
- **安全与磁盘隔离**：`runs/` 与本地密钥文件 `.sci_agent_local.json` 均被 `.gitignore` 排除，导出 ZIP 时自动剥离密钥与临时日志。
