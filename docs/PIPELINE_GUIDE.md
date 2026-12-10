# JiuwenSwarm 自动科研智能体系统 · 完整技术架构与代码级实现文档

> 本文档严格对照当前 `main` 分支最新源码编写，系统梳理**总体架构、模块职责、五阶段/七步骤代码级数据流、渐进式四子阶段 BFTS 树搜索算法、多源文献精读、双轮三视角同行评审与 VLM 闭环、全量可配置超参数、Web 科研实验台接口与安全机制，以及 openJiuwen 底座留痕体系**，可直接用于团队研发对齐、系统交付与答辩讲解。

---

## 一、总体架构与核心设计原则

### 1.1 端到端科研流水线全景

系统由 `ResearchOrchestrator.run()`（`sci_agent/orchestrator.py`）统一编排，对外呈现 **5 大科研阶段**，内部细分为 **7 个支持断点续跑与定向重跑的执行步骤**（`ideation` → `literature` → `method` → `experiments` → `analysis` → `writing` → `review`）：

```mermaid
flowchart LR
    U["用户输入：研究主题 + brief.json / 超参数配置"] --> S1
    S1["阶段 1：选题拆解与多候选新颖性 PK<br/>ideation.py + literature.py"] --> S2
    S2["阶段 2：多源文献综述审计与过滤<br/>literature.py"] --> S3A
    subgraph S3["阶段 3：方法形式化与四子阶段 BFTS 实验树"]
        S3A["3A. 方法规格冻结<br/>method.py"] --> S3B["3B. 4 子阶段 BFTS 树搜索<br/>bfts.py + sandbox.py + tree.py"]
    end
    S3B --> S4["阶段 4：确定性统计复算与结果分析<br/>analysis.py"]
    S4 --> S5A
    subgraph S5["阶段 5：论文写作、双轮三视角审稿与 PDF 编译"]
        S5A["5A. 7 章双语/ICLR 写作<br/>writeup.py"] --> S5B["5B. 双轮三视角审稿 + VLM 审图 + 修订 + 编译<br/>reviewer.py + writeup.py"]
    end
```

### 1.2 核心代码模块索引

| 目录 / 文件 | 核心职责 |
|---|---|
| `sci_agent/__main__.py` | CLI 入口：支持 `run`（全流程运行/续跑）、`web`（启动科研实验台）、`doctor`（依赖与 LaTeX 环境体检） |
| `sci_agent/orchestrator.py` | 7 步骤总编排器：处理断点续跑（`--resume`）、定向重跑（`--start-from`/`--only-stage`）、超参数解析、质量门禁与降级保护 |
| `sci_agent/config.py` | 不可变运行配置 `Config`（超时、模型路由、视觉模型、调用/Token 上限、严格模式）与环境变量加载 |
| `sci_agent/control.py` | 协作式运行控制（暂停/取消/追加补充要求）、三档预算预设 `BUDGET_PRESETS`、超参数强校验 `validate_stage_budgets` / `validate_hyperparams` |
| `sci_agent/ideation.py` | `IdeationAgent`：选题拆解、多源检索调度、3 候选方案生成、逐候选查重补搜、新颖性反思打分与准入门禁 |
| `sci_agent/literature.py` | 多源学术检索（arXiv Atom API + OpenAlex 国际/中文索引 + 本地 JSON/BibTeX/XML 导入）、跨源去重、arXiv PDF 下载与 `fitz`/`pypdf` 全文摘录、文献审计与受保护过滤 |
| `sci_agent/method.py` | 方法形式化规格设计（`method_spec.json`），强制绑定全部基线（`baseline_map`）与消融项（`ablation_map`） |
| `sci_agent/bfts.py` | 四子阶段渐进式最佳优先树搜索（`BestFirstTreeSearch` + `ExperimentManager`）：`draft`/`debug`/`improve` 调度、`Best-First` / `UCB` 父节点选择、`probe` 剪枝与 `min_delta` 跨阶段增益门禁 |
| `sci_agent/tree.py` | `SolutionTree` 与 `Node` 状态持久化（`bfts_tree.json`）、源码落盘（`scripts/exp_n00X.py`）、SHA-256 指纹与相对父节点的 Unified Diff |
| `sci_agent/sandbox.py` | 隔离实验执行沙箱：剥离 API 密钥、UTF-8 与中文字体配置、超时控制、`results.json` 与 PNG 像素/魔数硬校验 |
| `sci_agent/plotting.py` | 自动绘制四阶段 BFTS 演进拓扑图 `figures/search_tree.png` |
| `sci_agent/analysis.py` | 纯 Python 确定性统计复算（`summarize`）+ LLM 深度解读 + 正则数字白名单硬校验（阻断幻觉编造数值） |
| `sci_agent/writeup.py` | `WriteupAgent`：7 章节串联写作、引用键白名单校验、Markdown→LaTeX 安全转义、ICLR 2025 模板装配、定向修订与 `pdflatex`/`xelatex` 自动纠错编译 |
| `sci_agent/reviewer.py` | `ReviewerAgent`：三视角独立审稿集成（`methodology`/`novelty`/`clarity`）+ 元审稿去重合并 + VLM 视觉审图反馈接入 + 程序级 `enforce_decision_gate` 裁决门禁 |
| `sci_agent/llm.py` | OpenAI 兼容 LLM 客户端（`OpenAICompatibleLLM`）、流式回退、指数退避重试、VLM base64 审图、Token/调用硬上限与离线模拟引擎 `OfflineMockLLM` |
| `sci_agent/schema_retry.py` | 通用结构化输出校验与带报错原因的自动纠错重试封装 |
| `sci_agent/context_budget.py` | 跨阶段上下文裁剪器（`trim_idea`、`trim_papers`、`trim_nodes`、`trim_stderr`）与中英文自动识别 |
| `sci_agent/jiuwen_bridge.py` | `JiuwenRailGuard`：复用 `upstream_jiuwen_rails/common/` 执行消息冻结哈希校验与上下文预算计量 |
| `sci_agent/events.py` | 增量事件总线 `EventBus`，实时写入 `events.jsonl` 驱动前端状态与终端日志 |
| `sci_agent/web.py` | 单文件无外部依赖的 Web 科研实验台（`ThreadingHTTPServer` + REST API + 实验台前端 UI） |
| `sci_skills/*.md` | 模块化阶段技能指令库（6 个核心 Markdown 技能文件，每次加载均记入 `skill_loads.jsonl`） |

### 1.3 跨阶段四大工程铁律

1. **无状态短上下文 + 结构化产物交接**：每次 LLM 调用均构建独立的 2 条消息（`[system, user]`），不积累冗长对话历史；跨阶段信息完全通过经校验的 JSON 产物传递，配合 `context_budget.py` 精确控制上下文长度。
2. **强制 JSON 契约 + 失败自纠错**：请求启用 `response_format={"type": "json_object"}` 并以 `raw_decode` 容错模型尾部冗余文本；若字段缺失或违反业务约束，由 `schema_retry.py` 将具体错误反馈给模型自动重试。
3. **证据白名单与程序级门禁**：所有文献引用键必须来自真实检索白名单；结果分析中的每个数字必须命中 `results.json` 实测白名单；审稿裁决受 `enforce_decision_gate()` 硬约束（`Overall < 6.0` 或任一维度 `< 2` 时，程序强制将模型误判的 `Accept` 降级为 `Borderline reject` 或 `Reject`）。
4. **中英文双语自适应**：由 `resolve_language()` 根据用户配置或主题是否含中文自动切换全套流水线——英文走 `arXiv + OpenAlex 国际` + ICLR 2025 模板 + `pdflatex`；中文自动启用 `OpenAlex 中文学术库` + 中文 7 章节标题 + 中文字体 `matplotlib` + `xelatex` 编译。

---

## 二、五阶段 / 七步骤代码级数据流详解

### 阶段 1：选题拆解与多候选新颖性 PK（`ideation` → `topic_breakdown`）

- **入口**：`sci_agent/ideation.py::IdeationAgent.run()`
- **技能文件**：`sci_skills/ideation_and_novelty.md`
- **标准 LLM 调用次数**：9 次（含空检索词容错重试时最多 10 次）

| 步骤 | `stage` 标识 | 传入上下文 (`user` payload) | 模型输出契约 (JSON) | 程序动作与硬校验 |
|---|---|---|---|---|
| 1 | `topic_breakdown` | `topic`、`agent_axes`、`language`、`user_brief` | `problem`、`agent_axis`、`agent_link`、`subquestions`、`variables`、`metric`、`constraints`、`risks`、`falsifiable_prediction` | `schema_retry` 校验必填字段与 `agent_axis` 枚举，落盘 `topic_breakdown.json` |
| 2 | `search_terms` | `topic`、`breakdown`、`language`、`user_brief` | `queries_en` / `queries_zh`（兼容 `queries`/`search_terms`/`keywords`/`terms`） | 若未提取到有效词组则自动重试 1 次，仍空则回退至主题文本；并发/容错检索已勾选的 `arXiv` / `OpenAlex 国际` / `OpenAlex 中文`（每源篇数由 `papers_per_source` 控制，默认 12）；下载排名前 `pdf_fulltext_limit`（默认 8）篇 arXiv PDF 至 `literature/pdfs/` 并抽取前 `pdf_excerpt_chars`（默认 8000）字符正文；导出 `papers.json`、`search.json`、`references.bib` |
| 3 | `candidate_ideas` | `topic`、`breakdown` + 首轮全部文献（含 PDF 正文摘录） | `candidates`（**严格 3 个**标题互异方案，含 `title`/`problem`/`hypothesis`/`method_design`/`baselines`/`ablation_plan`/`evaluation_metric`） | `_validate_candidates` 校验数量、唯一性、所有必填字段与 `min_delta` 合法性 |
| 4–6 | `novelty_search` (×3) | `topic` + 单个候选方案 + 首轮文献 | 针对该候选的定向查重检索词 | 再次调用多源检索补充最接近的先驱论文，按 DOI / arXiv ID / 规范化标题跨源去重并入总文献库，刷新 `references.bib` |
| 7–9 | `novelty_reflection` (×3) | `topic` + 当前候选 + 合并后完整文献池 + 该候选补搜记录 | `novelty_reflection`（差异与撞车分析）、`cite_keys`、`scores`（`Interestingness` / `Feasibility` / `Novelty` 各 1–10 整数） | 校验分数范围；校验 `cite_keys` 至少含 1 条真实文献键（非法键自动重试最多 2 次） |
| 收尾 | 确定性排序与准入 | — | — | 按 `(总分, Novelty)` 降序排序；校验第 1 名总分 $\ge$ `min_total_score`（默认 18），落盘 **`idea.json`** |

---

### 阶段 2：多源文献综述审计与受保护过滤（`literature`）

- **入口**：`sci_agent/literature.py::review_literature()`、`filter_literature()`
- **技能文件**：`sci_skills/literature_review.md`
- **LLM 调用次数**：1 次（`literature_review`，带 `schema_retry`）

1. **逐篇文献审计**：传入 `topic`、`source`、`language` 及全部已检索论文，要求模型对每条 `cite_key` 给出相关性评分（`relevance`）、论文用途（`claim` / `compare` / `baseline` / `context`）与局限性（`limitation`），并汇总主题聚类与研究空白，落盘 `literature/review.json`。
2. **受保护噪声过滤**：`filter_literature()` 剔除低相关噪声文献，但**强制将 `idea["cite_keys"]` 加入保护白名单 `protected_keys`**，确保选题阶段引用的关键先驱工作绝不被误删；落盘 `literature/filtered.json` 并返回精炼文献池供后续阶段使用。

---

### 阶段 3：方法形式化规格与四子阶段 BFTS 实验树（`method` + `experiments`）

#### 3A. 方法形式化规格（`method`）
- **入口**：`sci_agent/method.py::design_method()`
- **技能文件**：`sci_skills/method_design.md`
- **LLM 调用次数**：1 次（`method_design`，带 `schema_retry`）
- **核心硬校验（`validate_spec`）**：
  - `steps` 至少包含 3 个可执行算法步骤（每步需含 `name`/`operation`/`description`/`inputs`/`outputs`）；
  - `hyperparameters` 为非空字典，`complexity` 给出时间/空间复杂度说明；
  - `baseline_map` **必须完整覆盖 `idea["baselines"]` 中的每一个基线**；
  - `ablation_map` **必须完整覆盖 `idea["ablation_plan"]` 中的每一项消融**；
  - 落盘 `method_spec.json`，作为后续 BFTS 代码生成的严格规格书。

#### 3B. 四子阶段渐进式最佳优先树搜索（`experiments`）
详见下方 **第三章**。

---

### 阶段 4：确定性统计复算与防幻觉结果分析（`analysis`）

- **入口**：`sci_agent/analysis.py::summarize()`、`analyze_results()`
- **技能文件**：`sci_skills/result_analysis.md`
- **LLM 调用次数**：1 次（`analysis`，带 `schema_retry`）

1. **纯 Python 统计汇总（`summarize`）**：自动定位 `main_table` 中的主指标列，识别所提方法行与最强基线行，精确计算 `absolute_gain`、`relative_gain`、各消融项差距 `ablation_gaps` 及分层差距，并递归收集 `results.json` 与 `stats` 中全部有限数值构建 **`recorded_values` 合法数字白名单**。
2. **LLM 深度解读 + 数字硬绑定校验（`validate_analysis`）**：模型输出 `findings`（`claim`/`evidence`/`implication`）与 `caveats`；程序用正则抽取所有出现的小数与百分比，**逐一比对是否命中 `recorded_values`（允许合理舍入精度）**，发现任何无来源数字立即打回重试。落盘 `analysis.json`。

---

### 阶段 5：分章论文撰写、双轮三视角审稿与 PDF 编译（`writing` + `review`）

#### 5A. 七章节串联写作（`writing`）
- **入口**：`sci_agent/writeup.py::WriteupAgent.write()`
- **技能文件**：`sci_skills/iclr_writeup.md`
- **LLM 调用次数**：7 次（按序生成 `Abstract` → `Introduction` → `Related Work` → `Method` → `Experiments & Results` → `Discussion & Limitations` → `Conclusion`）
- **上下文设计**：每次传入 `idea`、`results`、`figures`、`best_path`、`stage_winners`、`method_spec`、`analysis`、`literature_review`、`user_brief` 及**已写完的前序章节 `previous_sections`**；写 **`Related Work` 与 `Method`** 时自动保留每篇文献长达 **3000 字符的 PDF 正文摘录**，确保技术细节与对比准确。
- **格式与引用硬校验**：统一规范引用为 `\cite{cite_key}` 并校验全部键名存在于真实文献库；自动安装 `sci_agent/assets/iclr2025/` 样式文件，将非数学区域的 Markdown 粗体/斜体/代码安全转为 LaTeX 命令（保护 `$...$` 数学环境），程序自动装配真实结果表与图表引用，导出 `paper.md`、`paper.tex`、`references.bib`。

#### 5B. 双轮三视角集成审稿、VLM 审图闭环与自动编译（`review`）
- **入口**：`sci_agent/reviewer.py::ReviewerAgent.review()`、`sci_agent/writeup.py::refine()` & `compile()`
- **技能文件**：`sci_skills/iclr_peer_review.md`、`sci_skills/iclr_writeup.md`

| 步骤 | 隔离策略与调用 | 核心机制 |
|---|---|---|
| 1. 第 1 轮三视角初审 (`review_v1`) | 3 次完全隔离请求（`methodology` / `novelty` / `clarity`）+ 1 次 `meta_review` + 可选 1 次 `visual_review` | 审稿人仅可见 `paper.md` + `papers` + `results` + `figures`（与写作上下文彻底隔离）；程序汇总三视角均分并按 `(section, issue)` 归一化去重合并建议，由 `meta_review` 给出综合裁决并经 `enforce_decision_gate()` 校核；若配置了视觉模型（`VISION_MODEL_NAME`），将 `figures/*.png` 以 base64 送审，并将查出的图表问题自动转化为 `Experiments & Results` 章节的可执行修订项并入 `Weaknesses`。落盘 `review/review_v1.json`。 |
| 2. 第 1 轮定向修订 (`refine`) | 仅针对存在 `Weaknesses` 的章节调用 `revise_section` | 保留初稿 `review/draft.md`，逐章修订并导出 `review/revision_diff.json`（含前后 SHA-256 与 Unified Diff）。 |
| 3. 第 2 轮独立复审 (`review_v2`) | 默认同样启用**三视角集成 + 元审稿**（`review_ensemble_round2=True`，可在控制台切换） | 前后两轮采用一致的三视角评审口径，经 `enforce_decision_gate()` 裁决后落盘 `review/review_v2.json`。 |
| 4. 兜底修订与质量门禁 | 若 `review_v2` 未达 Clean Accept 且仍有 `Weaknesses`，追加第 2 轮修订（`revision_diff_v2.json`） | 根据终审裁决设置 `quality_gate`（`accepted` / `borderline` / `blocked`）；若为硬拒稿（`hard_reject`），拦截 PDF 编译并标记状态为 `needs_revision`。 |
| 5. 自动 LaTeX/PDF 编译 (`compile`) | 仅在编译失败时最多触发 2 次 `repair_latex` | 中文自动选用 `xelatex`，英文选用 `pdflatex`，执行完整 `latex → bibtex → latex × 2` 链路；报错时将编译日志回传模型修复语法并重试，落盘 `paper.pdf` 与 `pdf_status.json`。 |

---

## 三、核心算法深潜：四子阶段渐进式 BFTS 树搜索

### 3.1 四子阶段递进状态机

```mermaid
flowchart TD
    S1["2.1 initial_impl（初始实现）<br/>目标：跑通端到端可执行原型<br/>防饱和校准：基线指标落在 0.40–0.80"] -->|working_prototype 冠军 seed| S2
    S2["2.2 baseline_tuning（基线调优）<br/>目标：多分支搜索并确立最强基线<br/>严格报告基线自身指标"] -->|baseline 冠军 seed| S3
    S3["2.3 creative_research（创新探索）<br/>目标：实现核心方法并做多路进化<br/>门禁：gain = winner - baseline ≥ min_delta"] -->|通过 min_delta 门禁| S4
    S3 -.->|gain 未达标 / probe no_go| P["剪枝止损 (pruned)"]
    S4["2.4 ablation_and_plotting（消融与出图）<br/>目标：执行受控消融并生成 ≥2 张高分辨率 PNG"] --> OUT["复制最终 results.json + figures/<br/>自动绘制 figures/search_tree.png"]
```

### 3.2 节点调度决策逻辑（`BestFirstTreeSearch.select()`）

在每个子阶段的预算 `max_steps` 内，每一步按以下确定性优先级决策动作 `(action, parent)`：

1. **强制新分支 / 初始广度探索 (`draft`)**：若上一步模型返回 `probe_decision == "pivot"`，或当前子阶段已执行的 `draft` 节点数 `< num_drafts`，则基于上一子阶段冠军 `seed` 生成全新实现分支。
2. **报错自动修复 (`debug`)**：若当前子阶段存在状态为 `buggy`、尚未被扩展且 `debug_depth < max_debug_depth` 的叶子节点，则选中该节点，将完整源码与尾部 `stderr`（最多 4000 字符）回传模型执行定向修复。
3. **最优进化 (`improve`)**：当草稿已铺开且无待修复叶子时，从所有 `status == "ok"` 的节点中选出父节点继续迭代优化：
   - **`best_first` 策略（默认）**：严格选取当前有符号主指标最优的节点：
     $$v_i = \begin{cases} m_i, & \text{direction} = \text{max} \\ -m_i, & \text{direction} = \text{min} \end{cases}, \quad i^* = \arg\max_i v_i$$
   - **`ucb_explore` 策略（防局部早熟可选）**：将当前子阶段所有成功节点的主指标归一化至 $[0, 1]$，结合每个节点已被扩展的子节点次数 $n_i$ 与总访问量 $N = \sum_j (n_j + 1)$ 计算 UCB 评分：
     $$\text{UCB}(i) = \tilde{v}_i + 0.5 \sqrt{\frac{\ln(N + 1)}{n_i + 1}}$$
     在利用高分节点的同时，自动给尚未充分探索的次优潜力分支分配探索奖励。

### 3.3 科学门禁与沙箱契约

- **早停与剪枝门禁**：
  - `probe_decision == "no_go"`：模型判断路线不可行时立即终止并标记 `probe_no_go`；
  - `initial_drafts_failed`：多草稿全部失败且已无可用调试深度时提前剪枝；
  - `min_delta` 跨阶段增益门禁：`creative_research` 结束后严格计算 `gain = creative_winner - baseline_tuning_winner`，若未满足 `min_delta` 则直接剪枝阻断，防止无效方法混入论文；
  - **防天花板饱和约束**：`sci_skills/bfts_experiment_manager.md` 强制要求 `initial_impl` 与 `baseline_tuning` 校准实验难度与预算压力，避免基线打满 `1.0` 天花板导致后续失去区分度。
- **沙箱执行与产物校验（`sandbox.py`）**：
  - 每次执行创建独立工作目录 `executions/n00X/`，通过 `python -X utf8 -P` 运行，**环境变量白名单仅继承运行必需变量，彻底剥离 `API_KEY` 等密钥**；
  - 预置 `matplotlibrc` 中文字体回退链与 `Agg` 无头后端；
  - 强制校验 `results.json` 结构、有限数值（拒绝 `NaN`/`Inf`）、主指标 `name`/`direction`/`benchmark` 与 `metric_contract` 严格一致；在 `ablation_and_plotting` 阶段强制校验 `ablation_table` 非空且至少产出 2 张有效 PNG（检查 PNG 文件头魔数及最小分辨率 `1200 × 700`）。

---

## 四、可配置超参数体系与三档预设

系统将全部核心实验与资源超参数抽象为**带默认值的可选配置**（统一定义于 `sci_agent/control.py::BUDGET_PRESETS`），支持 Web 控制台实时调整、API 传入与 `brief.json` / `stage_budgets.json` 持久化：

| 预设档位 | BFTS 4 子阶段 `max_steps` (`2.1/2.2/2.3/2.4`) | `num_drafts` (`2.1/2.2/2.3/2.4`) | `max_debug_depth` | 总节点上限 | 每源文献篇数 | PDF 精读篇数 / 字数 | 单实验超时 | LLM 调用 / Token 上限 |
|---|---|---|---|---|---|---|---|---|
| `quick`（快速验证） | `3 / 2 / 2 / 2` | `1 / 1 / 1 / 1` | `1 / 1 / 1 / 1` | **9** | 10 | 3 篇 / 4,000 字 | 90s | 60 次 / 80 万 |
| `standard`（标准默认） | `5 / 5 / 6 / 4` | `1 / 2 / 3 / 1` | `2 / 2 / 2 / 2` | **20** | 12 | 8 篇 / 8,000 字 | 180s | 120 次 / 200 万 |
| `deep`（深度广搜） | `6 / 8 / 10 / 6` | `2 / 3 / 4 / 2` | `3 / 3 / 3 / 2` | **30** | 18 | 12 篇 / 12,000 字 | 300s | 220 次 / 450 万 |

- **全量校验边界（`validate_stage_budgets` / `validate_hyperparams`）**：
  - `max_steps` ∈ `[1, 30]`、`num_drafts` ∈ `[1, min(10, max_steps)]`、`max_debug_depth` ∈ `[0, 6]`；
  - `selection_policy` ∈ `{best_first, ucb_explore}`；
  - `papers_per_source` ∈ `[8, 25]`、`pdf_fulltext_limit` ∈ `[0, 20]`、`pdf_excerpt_chars` ∈ `[1000, 30000]`；
  - `experiment_timeout` ∈ `[30, 1800]`、`max_llm_calls` ∈ `[10, 1000]`、`max_total_tokens` ∈ `[50000, 50000000]`、`review_ensemble_round2` ∈ `{true, false}`。
- **自定义防覆盖保护**：`apply_preset(run_dir, preset, overwrite=False)` 在检测到已存在用户自定义的 `stage_budgets.json` 时绝不覆盖；参数解析优先级严格遵循 `CLI 显式参数 > brief.json 自定义值 > 预设默认值`。

---

## 五、科研实验台（Web Console）与人机协同机制

### 5.1 REST API 接口清单（`sci_agent/web.py`）

| 方法与路径 | 功能说明 |
|---|---|
| `GET /` | 返回科研实验台单页前端（含 KPI 仪表盘、5 阶段流水线导航、BFTS 拓扑可视化、论文/PDF 预览与审稿对比） |
| `GET /api/presets` | 返回 `quick` / `standard` / `deep` 三档完整超参数定义，供前端联动填充 |
| `GET /api/settings` / `POST /api/settings` | 读取（脱敏掩码）或保存本地模型配置至 `.sci_agent_local.json`（已入 `.gitignore`） |
| `POST /api/settings/test` | 发送 1-token 探活请求测试模型 API 连通性与响应耗时 |
| `GET /api/runs` | 列出 `runs/` 下按修改时间倒序排列的所有实验批次摘要 |
| `POST /api/runs` | 校验主题与全部超参数，初始化 `brief.json` 与 `stage_budgets.json`，后台拉起独立子进程执行流水线 |
| `GET /api/runs/<id>` | 返回指定批次的完整结构化产物（文献、方案、BFTS 树、脚本源码、结果表、图件列表、论文、审稿、超参数） |
| `GET /api/runs/<id>/events?after=<seq>` | 增量拉取 `events.jsonl` 实时推理/执行事件流与累计调用/Token 消耗 |
| `POST /api/runs/<id>/pause` \| `supplement` \| `resume` \| `revise` | 人机协同运行控制：请求暂停、追加中途约束、断点恢复、或按意见快照备份并定向重跑指定阶段 |
| `GET /api/runs/<id>/figures/<name>` / `download/<file>` / `bundle.zip` | 静态图件预览、单产物下载（`paper.md`/`paper.tex`/`references.bib`/`paper.pdf`）及整包 ZIP 导出（自动排除本地密钥与临时日志） |

### 5.2 前端交互与安全模型

- **科研演示导向的交互设计**：
  - 顶部 4 张核心 KPI 卡片实时汇总文献精读、BFTS 树规模与 Champion 指标、图表/PDF 交付、双轮审稿评分演进；
  - 主视图严格遵循科研自然顺序：`① 文献调研与选题 → ② BFTS 树搜索实验 → ③ 论文全文与图表 → ④ 多视角审稿与修订 → ⑤ 结构化产物索引`，点击顶部 5 阶段胶囊直接平滑切换对应标签页；
  - 轮询采用数据指纹增量更新，不打断正在展开阅读的源码/Diff；切换批次自动重置终端日志与事件游标。
- **本地安全防线**：仅监听 `127.0.0.1`、强制校验 `Host` 与 `Origin` 防 CSRF、响应注入严格 `Content-Security-Policy`、`RUN_ID` 正则与 `resolve()` 路径校验阻断目录穿越与符号链接读取、ZIP 打包与设置接口严格屏蔽 API Key。

---

## 六、openJiuwen 底座集成与可信留痕

- **架构衔接（`sci_agent/jiuwen_bridge.py`）**：保留仓库内 `upstream/`（openJiuwen 底座）与 `upstream_jiuwen_rails/`（协作护栏基座）不改动；在 `sci_agent` 每次 LLM 调用前后通过 `JiuwenRailGuard` 复用 `upstream_jiuwen_rails/common/` 执行：
  1. **消息冻结校验**：记录每次发往大模型的 `messages` 的 SHA-256 哈希，确保运行时上下文未被静默篡改；
  2. **上下文预算计量**：统计各阶段输入/输出规模与调用耗时；
  3. **双日志一一关联**：同步落盘 `rail_trace.jsonl` 与 `llm_calls.jsonl`，形成全链路可回溯的科研实验审计证据。

---

## 七、测试验证体系与启动方式

### 7.1 自动化测试覆盖（`sci_tests/`，共 95 条用例全绿）

- `test_bfts_and_ideation.py`：4 子阶段渐进顺序、Best-First 调度、候选排序与预算校验；
- `test_e2e_ai_scientist_v2.py`：离线与模拟 Live 端到端全流水线、审稿隔离验证、沙箱非法产物拦截与视觉请求构造；
- `test_gates_and_budget.py`：选题准入门禁、无效引用重试、`min_delta` 增益剪枝、`probe(no_go/pivot)`、审稿去重与程序级裁决门禁、硬拒稿拦截 PDF 编译、调用/Token 硬上限、5 阶段顺序与数字白名单校验；
- `test_literature.py`：arXiv 检索与零命中放宽、PDF 正文抽取、本地书目导入与元信息保留；
- `test_live_product_readiness.py`：技能文件完整性、Schema 自动重试、非 Recall 指标双向支持、文献过滤与 ICLR 资产安装；
- `test_multilingual_and_openalex.py`：OpenAlex 中英文检索与倒排摘要还原、中文 BibTeX、中文端到端流水线与断点续修；
- `test_web_console.py` & `test_web_client_interactive.py`：Web 控制台 API、掩码设置、增量事件流、暂停/追加/恢复/修订、ZIP 密钥隔离、超参数预设与自定义持久化、`UCB` 策略与 VLM 审图反馈闭环。

### 7.2 快速启动命令

```powershell
# 1. 环境体检（检查 Python 科学计算库与 MiKTeX/XeLaTeX）
python -m sci_agent doctor

# 2. 启动 Web 科研实验台（浏览器访问 http://127.0.0.1:8765，或直接双击 start_client.bat）
python -m sci_agent web --runs-dir runs --port 8765

# 3. 命令行直接运行标准真实实验（需已配置 DEEPSEEK_API_KEY / API_KEY）
python -m sci_agent run --mode live --compile-pdf --topic "Your Research Topic" --output runs/my_run

# 4. 运行全量自动化回归测试
python -m pytest -q
```
