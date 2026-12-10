# Sci Agent 五阶段代码级技术架构文档

> 本文档严格对照当前 `main` 分支真实源码（`sci_agent/`）编写，逐阶段拆解**调用时机、大模型上下文（System/User）、产出 JSON、代码校验逻辑与落盘产物**，可直接用于团队研发对齐与结题答辩准备。

---

## 一、总体架构全景

系统由 `ResearchOrchestrator.run()`（`sci_agent/orchestrator.py`）统一调度，对外呈现 **5 大科研阶段**（内部对应 **7 个可断点续跑的执行步**）：

```mermaid
flowchart LR
    U["用户输入：一句话主题 + 可选约束 brief.json"] --> S1
    S1["阶段 1：选题拆解与候选 PK<br/>ideation.py + literature.py"] --> S2
    S2["阶段 2：文献综述审计与过滤<br/>literature.py"] --> S3A
    subgraph S3["阶段 3：方法设计与四子阶段 BFTS 实验"]
        S3A["3A. 方法形式化规格<br/>method.py"] --> S3B["3B. 4 子阶段 BFTS 树搜索<br/>bfts.py + sandbox.py + tree.py"]
    end
    S3B --> S4["阶段 4：统计复算与结果分析<br/>analysis.py"]
    S4 --> S5A
    subgraph S5["阶段 5：论文写作、三视角审稿与 PDF 编译"]
        S5A["5A. 7 章双语/ICLR 写作<br/>writeup.py"] --> S5B["5B. 三审稿人集成 + 修订 + 复审 + 编译<br/>reviewer.py + writeup.py"]
    end
```

### 跨阶段统一调用原则（`sci_agent/llm.py` + `sci_agent/jiuwen_bridge.py`）
1. **每次 LLM 调用都是全新的 2 条消息上下文（`[system, user]`）**：不拼接冗长的聊天历史，通过结构化 JSON 产物在阶段间精准交接，并用 `context_budget.py` 裁剪超长文献/节点列表。
2. **强制 JSON 契约 + 自动重试（`schema_retry.py`）**：请求启用 `response_format={"type": "json_object"}` 与 `raw_decode` 尾部容错；字段校验失败时把报错原因回传模型自动纠错重试。
3. **openJiuwen 底座留痕（`jiuwen_bridge.py`）**：每次调用前后由 `JiuwenRailGuard` 复用 `upstream_jiuwen_rails/common/` 执行消息冻结 SHA-256 校验与上下文预算计量，分别落盘 `rail_trace.jsonl` 与 `llm_calls.jsonl`（通过调用 ID 一一对应）。
4. **中英文自动适配（`context_budget.py::resolve_language`）**：含中文主题默认切中文流水线（中文检索走 OpenAlex 中文索引、中文 7 章标题、`xelatex` 编译）；英文主题默认走 arXiv + 官方 ICLR 2025 模板 + `pdflatex` 编译。

---

## 二、逐阶段代码级详解

### 阶段 1：选题拆解与多候选新颖性 PK（`ideation` → `topic_breakdown`）

- **入口文件**：`sci_agent/ideation.py::IdeationAgent.run()`、`sci_agent/literature.py`
- **加载技能**：`sci_skills/ideation_and_novelty.md`
- **总 LLM 调用次数**：固定 **9 次**（1 次选题拆解 + 1 次首轮检索词 + 1 次生成 3 候选 + 3 次候选补搜词 + 3 次新颖性反思打分）

| 顺序 | 调用阶段 (`stage`) | 传入上下文 (`user` payload) | 模型产出 (JSON) | Python 工具动作与硬校验 |
|---|---|---|---|---|
| 1 | `topic_breakdown` | `topic`、`agent_axes`（`context_engineering` / `memory_engine` / `self_evolution`）、`language`、`user_brief` | `problem`、`agent_axis`、`agent_link`、`subquestions`、`variables`、`metric`、`constraints`、`risks`、`falsifiable_prediction` | 校验必填字段与 `agent_axis` 枚举，落盘 `topic_breakdown.json` |
| 2 | `search_terms` | `topic`、`breakdown`、`language`、`user_brief` | 中英文检索词组 `queries_en` / `queries_zh`（兼容 `queries`） | 联网调用 arXiv（自动拆关键词 `AND`/`OR` + 零命中放宽）和/或 OpenAlex 多源检索；下载 **Top-3 arXiv PDF** 到 `literature/pdfs/` 并用 `fitz`/`pypdf` 抽取 ~3500 字正文；导出 `papers.json`、`search.json`、`references.bib` |
| 3 | `candidate_ideas` | `topic`、`breakdown` + **首轮全部文献**（含前 3 篇 PDF 正文片段） | `candidates`（**正好 3 个**标题互异的完整方案，含 `title / problem / hypothesis / method_design / baselines / ablation_plan / evaluation_metric`） | `_validate_candidates` 严格校验数量、唯一性与全部必填项 |
| 4–6 | `novelty_search`（×3） | `topic` + **当前 1 个候选** + 首轮文献 | 针对该候选的查重检索词 | 再次调用 arXiv/OpenAlex 补搜最相似论文，按 ID 去重并入总文献库并更新 `references.bib` |
| 7–9 | `novelty_reflection`（×3） | `topic` + **当前候选** + **合并后全部文献** + 该候选补搜记录 | `novelty_reflection`（撞车分析）、`cite_keys`、`scores`（`Interestingness` / `Feasibility` / `Novelty` 各 1–10 整数） | 校验分数范围；校验 `cite_keys` 必须全部在真实文献白名单中 |
| 收尾 | 纯 Python 确定性排序 | — | — | 按 `(总分, Novelty)` 降序排列；检查第 1 名总分 $\ge$ 准入门槛（默认 `min_total_score=18`），落盘 **`idea.json`** |

- **阶段 1 产出文件**：`topic_breakdown.json`、`idea.json`、`literature/papers.json`、`literature/pdfs/*.pdf`、`literature/search.json`、`references.bib`。

---

### 阶段 2：文献综述审计与相关度过滤（`literature`）

- **入口文件**：`sci_agent/literature.py::review_literature()`、`filter_literature()`
- **加载技能**：`sci_skills/literature_review.md`
- **总 LLM 调用次数**：**1 次**（`literature_review`）

| 步骤 | 传入上下文 (`user` payload) | 模型产出 / 代码行为 |
|---|---|---|
| 1. 文献综述审计（LLM） | `topic`、`source`、`language`、所有已检索论文（`papers`） | 逐篇评估每条文献的 `cite_key`、相关性与方法定位，输出主题聚类与研究空白，落盘 `literature/review.json` |
| 2. 文献过滤（纯 Python） | `literature/review.json`、`papers`、`protected_keys=idea["cite_keys"]` | 剔除与主题无关的噪声论文，但**强制保护 `idea.json` 中已引用的核心文献不被误删**，落盘 `literature/filtered.json` 并返回精炼后的文献列表供下游方法设计与写作使用 |

- **阶段 2 产出文件**：`literature/review.json`、`literature/filtered.json`。

---

### 阶段 3：方法形式化设计与四子阶段 BFTS 实验（`method` + `experiments`）

阶段 3 包含两个紧密咬合的子步骤：**先冻结可执行方法规格，再跑 4 子阶段渐进式最佳优先树搜索（Progressive BFTS）**。

#### 3A. 方法形式化规格（`method`）
- **入口文件**：`sci_agent/method.py::design_method()`
- **加载技能**：`sci_skills/method_design.md`
- **LLM 调用次数**：**1 次**（`method_design`，带 schema 自动重试）
- **传入上下文**：裁剪后的 `idea`、精炼后的 `papers`、`literature_review`、`user_brief`
- **产出与硬校验（`validate_spec`）**：
  - `steps`（至少 3 步，每步含 `name / operation / description / inputs / outputs`）
  - `hyperparameters`（非空字典）、`complexity`（复杂度说明）
  - `baseline_map`（**必须覆盖 `idea["baselines"]` 中的每一个基线**）
  - `ablation_map`（**必须覆盖 `idea["ablation_plan"]` 中的每一项消融**）
  - `predictions`（可证伪预测列表）
- **落盘产物**：`method_spec.json`

#### 3B. 四子阶段渐进式树搜索 BFTS（`experiments`）
- **入口文件**：`sci_agent/bfts.py::ExperimentManager.run()`、`BestFirstTreeSearch`、`sci_agent/sandbox.py`、`sci_agent/tree.py`
- **加载技能**：`sci_skills/bfts_experiment_manager.md`（到 2.4 阶段额外加载 `sci_skills/ablation_and_plotting.md`）

| 子阶段 (`stage`) | 默认预算 (`max_steps` / `num_drafts` / `max_debug_depth`) | 种子父节点 (`seed`) | 晋级 / 剪枝门禁 |
|---|---|---|---|
| **3.1 `initial_impl`** | 5 / 1 / 2 | 无 (`None`) | 跑通首个有效节点即以 `working_prototype` 提前晋级 |
| **3.2 `baseline_tuning`** | 3 / 2 / 2 | 3.1 冠军 | 多分支调优基线；模型可返回 `stop_stage` 提前晋级 |
| **3.3 `creative_research`** | 4 / 2 / 2 | 3.2 冠军 | 阶段结束校验相对基线增益是否满足 `min_delta`（不达标则触发 `min_delta_not_met` 剪枝止损） |
| **3.4 `ablation_and_plotting`** | 3 / 1 / 2 | 3.3 冠军 | 强制校验产出 `ablation_table` 与至少 2 张有效 PNG 图件 |

- **每一步的树调度策略（`BestFirstTreeSearch.select()`）**：
  1. 若 `force_draft=True`（上一步模型给出 `probe_decision="pivot"`）或本阶段 `draft` 数 `< num_drafts` → **`draft`**（基于上阶段冠军 `seed` 开新分支）；
  2. 若存在未修复且 `debug_depth < max_debug_depth` 的 `buggy` 叶子节点 → **`debug`**（基于该报错节点）；
  3. 否则挑选当前子阶段主指标最高的 `ok` 节点 → **`improve`**（最佳优先进化）。
- **每次调用上下文（`experiment_<action>`）**：
  - 必传：`stage`、`step`、`action`、`idea`、`method_spec`、`budget`、`metric_contract`、`nodes`（本阶段已有节点摘要）、`stage_winners`、`user_brief`；
  - 若有父节点：附带父节点摘要 + **完整父节点源码 `code`**；若父节点 `buggy` 则附带裁剪后的 **`stderr`**，若 `ok` 则附带父节点 **`results.json`**。
- **沙箱执行与落盘（`sandbox.execute()`）**：
  - 写入 `scripts/exp_n00X.py`，记录 `code_sha256` 和相对父节点的统一 `code_diff`；
  - 在隔离目录 `executions/n00X/` 下以 `python -E -P` 子进程运行（剥离模型 API Key、保留用户级 Python 环境、带超时限制）；
  - 强制校验 `results.json`（主指标名称、方向、协议 `benchmark` 不得偷改）及 PNG 图件；
  - 全部 4 子阶段完成后，将最终冠军的 `results.json` 和图件复制到 run 根目录，并由 `plotting.plot_tree()` 自动生成 `figures/search_tree.png`。
- **阶段 3 产出文件**：`method_spec.json`、`bfts_tree.json`、`scripts/exp_n00*.py`、`executions/n00*/`、`results.json`、`figures/*.png`（含 `search_tree.png`）。

---

### 阶段 4：确定性统计复算与 LLM 联动结果分析（`analysis`）

- **入口文件**：`sci_agent/analysis.py::summarize()`、`analyze_results()`
- **加载技能**：`sci_skills/result_analysis.md`
- **LLM 调用次数**：**1 次**（`analysis`，带 schema 与数字校验重试）

| 步骤 | 执行方式 | 具体行为与校验 |
|---|---|---|
| 1. 确定性统计汇总 (`summarize`) | 纯 Python | 自动定位主指标列，识别 `Proposed/本方法` 与最强基线，精确计算 `absolute_gain`、`relative_gain`、各消融项差距 `ablation_gaps`、噪声分层差距 `noise_gap`，并递归收集全部合法有限数值生成 **`recorded_values` 数字白名单** |
| 2. LLM 深度解读 (`analyze_results`) | LLM 调用 | 传入 `idea`、`method_spec`、`stats`、`results`、`user_brief`；要求输出 `findings`（每条含 `claim / evidence / implication`）与 `caveats`（局限说明） |
| 3. 数字硬绑定校验 (`validate_analysis`) | 纯 Python | 正则抽取所有 `findings` 与 `caveats` 中出现的小数与百分比（`FIGURE_PATTERN`），**逐一核对是否命中 `recorded_values` 白名单**，发现任何未记录数字立刻报错触发重试，彻底阻断“分析阶段口算编数字” |

- **阶段 4 产出文件**：`analysis.json`（含 `stats`、`findings`、`caveats`、`linked_llm: true`）。

---

### 阶段 5：分章论文写作、三视角审稿修订与 PDF 编译（`writing` + `review`）

#### 5A. 分章写作（`writing`）
- **入口文件**：`sci_agent/writeup.py::WriteupAgent.write()`
- **加载技能**：`sci_skills/iclr_writeup.md`
- **LLM 调用次数**：固定 **7 次**（依次撰写 `Abstract` → `Introduction` → `Related Work` → `Method` → `Experiments & Results` → `Discussion & Limitations` → `Conclusion`；中文模式自动映射为对应中文标题）
- **每次调用上下文（`write_section`）**：
  - `idea`、`papers`（写 `Related Work` 时自动保留长达 1200 字的 PDF 正文摘录）、`results`、`figures`、`best_path`、`stage_winners`、`method_spec`、`analysis`、`literature_review`、`user_brief`、`language`、以及**已写完的前序章节 `previous_sections`**。
- **代码硬校验（`_validate_prose`）**：
  - 统一规范引用格式为 `\cite{cite_key}`，校验所有引用键必须存在于真实检索文献白名单中；`Related Work` 强制至少包含 1 条真实引用；校验失败自动提示纠错重试 1 次。
- **双格式导出与行内格式转换（`_export`）**：
  - 自动将 `sci_agent/assets/iclr2025/`（`iclr2025_conference.sty` / `.bst` / `fancyhdr.sty` / `natbib.sty`）复制到输出目录；
  - 将正文非数学区域的 Markdown `**粗体**`、`*斜体*`、`` `代码` `` 安全转为 `\textbf{}` / `\emph{}` / `\texttt{}`（保护 `$...$` 数学公式与 `\cite{}`），由程序直接装配真实结果表与图引用，导出 `paper.md`、`paper.tex`、`references.bib`。

#### 5B. 三审稿人集成、定向修订与 PDF 编译（`review`）
- **入口文件**：`sci_agent/reviewer.py::ReviewerAgent.review()`、`sci_agent/writeup.py::refine()` & `compile()`
- **加载技能**：`sci_skills/iclr_peer_review.md`、`sci_skills/iclr_writeup.md`

| 步骤 | 调用次数与上下文隔离 | 具体行为 |
|---|---|---|
| 1. 三视角独立初审 (`review_v1`) | **3 次独立隔离请求**（`methodology` / `novelty` / `clarity`）+ **1 次 `meta_review`** + 可选 1 次 `visual_review` | 每位审稿人只拿到 `paper.md` + `papers` + `results` + `figures`（完全看不到写作历史）；按 ICLR 维度打分（`Originality/Quality/Clarity/Significance` 1–4、`Overall` 1–10、`Confidence` 1–5）；程序取均分并去重 `Weaknesses`，由元审稿给出综合裁决；若配置了 `VISION_MODEL_NAME` 则以 base64 PNG 审图，否则记 `skipped`。落盘 `review/review_v1.json` |
| 2. 第 1 轮定向修订 (`refine`) | 仅针对有 `Weaknesses` 的章节逐章调用 `revise_section` | 只改被审稿人点名的章节，保留原稿 `review/draft.md`，落盘 `review/revision_diff.json`（含前后 SHA-256、整稿 Diff 与分章 Diff） |
| 3. 独立复审 (`review_v2`) | **1 次独立隔离请求** | 对修订后稿件重新打分裁决，落盘 `review/review_v2.json` |
| 4. 第 2 轮兜底修订与质量门禁 | 若 `review_v2` 仍有 `Weaknesses` 且未达 Clean Accept，再执行第 2 轮 `refine`（落盘 `revision_diff_v2.json`） | 根据最终裁决设置 `quality_gate`（`accepted` / `borderline` / `blocked`）；若判定硬拒稿（`hard_reject`），拦截 PDF 编译并置状态为 `needs_revision` |
| 5. 自动编译 PDF（`compile`） | 仅当编译报错时最多触发 **2 次 `repair_latex`** | 检测到中文自动选用 `xelatex`，否则用 `pdflatex`，按 `latex → bibtex → latex × 2` 完整编译，报错自动把日志回传模型修 LaTeX，落盘 `paper.pdf` 与 `pdf_status.json` |

---

## 三、控制流、断点续跑与 Web 交互机制

- **运行控制与断点续跑（`sci_agent/control.py` + `orchestrator.py`）**：
  - 每个阶段入口均调用 `check_control()` 检查 `control.json`，支持随时**暂停（`RunPaused`）、追加用户补充要求（`brief.json`）、取消（`RunCancelled`）**；
  - 支持 `--resume` 从 `run_summary.json` 的 `completed_stages` 断点续跑，以及 `--start-from` / `--only-stage` 单阶段重跑；
  - 支持预算预设（`apply_preset`）与 `max_llm_calls` / `max_total_tokens` 硬上限保护。
- **实时事件流与中文 Web 控制台（`sci_agent/events.py` + `sci_agent/web.py` + `start_client.bat`）**：
  - 编排器与 LLM 网关实时向 `events.jsonl` 写入阶段进度百分比、事件类型与摘要；
  - 浏览器打开 `http://127.0.0.1:8765`（或双击 `start_client.bat`）即可提交任意中英文主题、实时查看 5 阶段进度、审阅文献/方案/BFTS 进化树/源码 Diff/结果分析/双语论文与审稿对比。

---

## 六、可配置超参数与 Web 控制台调优（去玩具化升级）

为避免默认搜索树过薄、文献精读篇数受限或审稿口径不一致，系统将所有关键研究与执行参数均抽象为**带默认值的可选超参数**，并在 Web 控制台的「高级科研与 BFTS 树搜索超参数」折叠面板中直接暴露（同时支持 `GET /api/presets` 与 `POST /api/runs` API 传入）：

| 预设档位 | BFTS 4 子阶段 `max_steps` (`2.1 / 2.2 / 2.3 / 2.4`) | 总节点上限 | 每源文献篇数 | PDF 精读篇数 / 摘录字数 | 单实验超时 | LLM 调用 / Token 上限 |
| --- | --- | --- | --- | --- | --- | --- |
| `quick`（快速演练） | `3 / 2 / 2 / 2` | **9** | 10 | 3 篇 / 4,000 字 | 90s | 60 次 / 80 万 |
| `standard`（标准默认） | `5 / 5 / 6 / 4` | **20** | 12 | 8 篇 / 8,000 字 | 180s | 120 次 / 200 万 |
| `deep`（深度广搜） | `6 / 8 / 10 / 6` | **30** | 18 | 12 篇 / 12,000 字 | 300s | 220 次 / 450 万 |

- **BFTS 节点选择策略 (`selection_policy`)**：默认 `best_first`（严格对齐 *The AI Scientist-v2* 原论文的最优优先策略），可选 `ucb_explore`（对已多次扩展的父节点施加 UCB 探索惩罚，防止局部早熟收敛）。
- **自定义保护机制**：用户在控制台或 `brief.json` / `stage_budgets.json` 中自定义的 BFTS 超参数受 `apply_preset(..., overwrite=False)` 保护，不会被预设覆盖。
- **审稿与 VLM 闭环**：复审默认同样启用**三视角集成 + 元审稿**（`review_ensemble_round2=True`，可选关闭）；若配置了视觉模型，`visual_review` 查出的图表问题会自动转化为 `Experiments & Results` 章节的可执行修订意见并反馈给 `WriteupAgent.refine()`。

