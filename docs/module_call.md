# 模块调用链（module_call）

- 基线：`main@9470a01c` + 闭环门禁整改（提交 `ba640b9`）
- 入口：`python -m sci_agent run --topic "<topic>" --mode offline --output runs/<id>`
- 目标：说明从 CLI 到 PDF 的实际调用顺序、数据流与落盘产物，不描述未实现的路径

---

## 一、入口与配置层

| 顺序 | 代码位置 | 行为 |
|---|---|---|
| 1 | `sci_agent/__main__.py:main` | 解析 `run` / `web` / `doctor` 三个子命令 |
| 2 | `sci_agent/config.py:Config.__post_init__` | 校验 mode、timeout、文献来源互斥、预算字段 |
| 3 | `sci_agent/config.py:Config.from_env` | 读取 `API_KEY`、`MAX_LLM_CALLS`、`MAX_TOTAL_TOKENS`，CLI 覆盖环境变量 |
| 4 | `sci_agent/__main__.py:72-77` | 构造 `Config` 并调用 `ResearchOrchestrator.run(reserved=...)` |
| 5 | `sci_agent/orchestrator.py:ResearchOrchestrator.__init__` | 绑定 `config`、`output`、可选注入的 `llm` |

`--reserved-output` 时要求输出目录已存在且除 `console.log` 外为空；否则新建。

---

## 二、运行编排层

`ResearchOrchestrator.run` 维护 `run_summary.json`，并记录 `completed_stages`：

```text
ideation → experiments → writing → review → complete
```

每个阶段完成时追加到 `completed_stages`。若 `writing` 已完成且
`config.strict` 为假，后续阶段异常降级为 `status="degraded"`；
前置阶段失败保持 `status="failed"` 并向上抛出。

### 1. 选题

```text
IdeationAgent(llm, skills, output).run(topic, live=..., literature_file=...)
  ├─ Skills.load("ideation_and_novelty")          读取 sci_skills/ideation_and_novelty.md
  ├─ llm.complete("search_terms", ...)            生成检索词
  ├─ llm.complete("candidate_ideas", ...)         生成 3 个候选
  ├─ llm.complete("novelty_search", ...)          文献检索
  ├─ llm.complete("novelty_reflection", ...)      逐候选评分与引用
  ├─ _validate_candidate(...)                     校验 evaluation_metric 与 min_delta
  ├─ 无效 cite_keys → 携带合法键重试 1 次，仍无效则 raise ValueError
  ├─ 排序后总分 < min_total_score(18) → raise ValueError
  └─ 写出 idea.json、literature/papers.json、literature/search.json
```

返回 `(papers, idea)`，`idea` 内保留全部候选与选中项。

### 2. 实验（BFTS）

```text
ExperimentManager(llm, skills, output, timeout, budgets).run(idea)
  for stage in [initial_impl, baseline_tuning, creative_research, ablation_and_plotting]:
    BestFirstTreeSearch.select(force_draft)
      ├─ draft  / debug / improve
      └─ probe_decision: go / pivot(强制下一轮 draft) / no_go(剪枝抛错)
    llm.complete("experiment_<action>", ...)       返回 code 或 stop_stage
    ExperimentManager._execute(node, code, metric)
      └─ sandbox.execute(...)                      子进程执行，校验指标协议
    阶段结束校验：
      ├─ 初始 draft 全失败且无可 debug 叶 → status=pruned, reason=initial_drafts_failed
      └─ creative_research 增益不足 → status=pruned, reason=min_delta_not_met
  写出 bfts_tree.json、executions/<node>/、results.json、figures/
```

返回 `(results, figures, champion)`。

### 3. 写作

```text
WriteupAgent(llm, skills, output).write(idea, papers, tree, results, figures)
  ├─ Skills.load("iclr_writeup")
  ├─ 7 个章节：Abstract / Introduction / Related Work / Method /
  │            Experiments & Results / Discussion & Limitations / Conclusion
  ├─ llm.complete("write_section", ...)          逐章节生成
  ├─ _validate_prose(...)                        校验引用键、图表路径、数字来源
  ├─ _export()                                   写出 paper.md、paper.tex、references.bib
  └─ _latex() / _markdown()                      按结果重建表格与图注
```

### 4. 首轮审查

```text
ReviewerAgent(llm, skills, output).review(..., round_number=1)
  ├─ 3 个独立视角：methodology / novelty / clarity
  ├─ _meta_review(panel)
  │   ├─ 按 (section, 归一化 issue) 去重并合并 recommendation
  │   ├─ llm.complete("meta_review", ...)        返回 Decision
  │   └─ enforce_decision_gate(...)              低分 Accept 被程序覆写
  └─ 写出 review/review_v1.json
```

### 5. 首轮返修

```text
WriteupAgent.refine(manuscript, review_v1["Weaknesses"], round_number=1)
  ├─ 按 section 路由 weakness
  ├─ llm.complete("revise_section", ...)
  └─ 写出 review/draft.md、review/revision_diff.json
```

### 6. 二轮复审与二轮返修

```text
ReviewerAgent.review(..., round_number=2)
  ├─ 单视角复审 + enforce_decision_gate
  └─ 写出 review/review_v2.json

if review_v2["Weaknesses"] and not clean_accept:
    WriteupAgent.refine(revised, review_v2["Weaknesses"], round_number=2)
      └─ 写出 review/draft_v2.md、review/revision_diff_v2.json（不覆盖首轮）
```

### 7. 质量门与编译

```text
hard_reject = "reject" in decision and "borderline" not in decision
if hard_reject and config.compile_pdf:
    pdf_status.json = {"status": "blocked_by_review", ...}
    run_summary.status = "needs_revision"
else:
    WriteupAgent.compile(config.compile_pdf, config.timeout)
      ├─ 检测 paper.tex 含 CJK → 优先 xelatex
      ├─ 回退 pdflatex
      └─ 写出 pdf_status.json
```

`run_summary.json` 同时记录 `review_decision`、`review_overall`、`quality_gate`。

---

## 三、数据流

```text
topic
  → papers (literature/papers.json)
  → idea   (idea.json)
  → tree   (bfts_tree.json)
  → results(results.json) + figures(figures/*.png)
  → manuscript(paper.md / paper.tex + references.bib)
  → review_v1 → draft/revision_diff → review_v2 → draft_v2/revision_diff_v2
  → pdf_status.json / run_summary.json
```

## 四、可观测点

| 文件 | 内容 |
|---|---|
| `run_summary.json` | status、completed_stages、champion、metric、review_decision、quality_gate |
| `llm_calls.jsonl` | 每次调用的 stage、usage、耗时、rail_guard；预算超限事件记 `budget_exceeded` |
| `skill_loads.jsonl` | 每次技能加载的 stage 与文件 |
| `rail_trace.jsonl` | 消息冻结校验与调用护栏轨迹 |
| `bfts_tree.json` | 每阶段 status、reason、stage_best_node 与节点树 |
| `review/review_v*.json` | 分数、weaknesses、decision、`gate_overridden`（如有） |

## 五、错误路径

- 无 topic：`ValueError("A nonempty research topic is required")`
- 选题总分不足：`ValueError`，不进入实验
- 无效引用：重试 1 次后 `ValueError`
- 探针 `no_go` / 初始 draft 全失败 / 增益不足：`RuntimeError` + `status="pruned"`
- 预算超限：`BudgetExceededError`（`RuntimeError` 子类），`review_figures` 不吞
- `writing` 之后失败：`status="degraded"`（非 strict）
- 硬拒绝：`status="needs_revision"`，阻断 PDF