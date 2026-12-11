# 模块调用链（module_call）

- 对应版本：JiuwenSwarm `main` 分支（最新全量升级版）
- 入口：`python -m sci_agent run` / `python -m sci_agent web` / `python -m sci_agent doctor`
- 目标：说明从 CLI / Web 启动到最终 PDF 输出的真实调用顺序、数据流与落盘产物

---

## 一、入口、预设与编排层

| 顺序 | 代码位置 | 行为 |
|---|---|---|
| 1 | `sci_agent/__main__.py:main` | 解析 `run` / `web` / `doctor` 子命令与 `--resume` / `--start-from` / `--only-stage` / `--compile-pdf` 参数 |
| 2 | `sci_agent/web.py` | 提供科研实验台 UI 与 REST API（`/api/presets`、`/api/settings`、`/api/runs`、`events`、`pause`/`supplement`/`resume`/`revise`、`bundle.zip`） |
| 3 | `sci_agent/control.py` | 校验并持久化 `brief.json`、`stage_budgets.json`（`validate_stage_budgets` / `validate_hyperparams`），通过 `apply_preset(..., overwrite=False)` 保护自定义超参数 |
| 4 | `sci_agent/config.py` | 校验 `mode`、`timeout`（默认 180s）、文献源互斥及调用/Token 上限，CLI 显式参数优先于 `brief.json` 与预设 |
| 5 | `sci_agent/orchestrator.py:ResearchOrchestrator.run` | 按 7 个可续跑步骤依次编排并实时更新 `run_summary.json` 与 `events.jsonl` |

---

## 二、七步骤主流水线调用链

```text
ideation → literature → method → experiments → analysis → writing → review → complete
```

### 1. 选题拆解与多源检索（`ideation`）
```text
IdeationAgent.run(topic, live=..., sources=..., papers_per_source=..., pdf_fulltext_limit=..., pdf_excerpt_chars=...)
  ├─ call_with_schema_retry("topic_breakdown")         → topic_breakdown.json
  ├─ search("search_terms")                            → arXiv + OpenAlex(国际/中文) 联合检索 + PDF 精读
  │                                                      写出 literature/papers.json、pdfs/*.pdf、search.json、references.bib
  ├─ call_with_schema_retry("candidate_ideas")         → 裁剪文献上下文，生成 3 个互异候选
  ├─ for candidate in candidates:
  │    ├─ search("novelty_search")                     → 逐候选补搜查重并去重合并
  │    └─ call_with_schema_retry("novelty_reflection") → 优先带 PDF 摘录与命中文献反思打分
  └─ 排序 + 准入门禁 (>= 18)                           → idea.json
```

### 2. 文献综述审计与受保护过滤（`literature`）
```text
review_literature(...)  → literature/review.json（逐篇相关性/用途/局限）
filter_literature(..., protected_keys=idea["cite_keys"]) → literature/filtered.json
```

### 3. 方法形式化规格（`method`）
```text
design_method(...) → 校验 steps / hyperparameters / baseline_map / ablation_map → method_spec.json
```

### 4. 四子阶段 BFTS 实验树搜索（`experiments`）
```text
ExperimentManager(llm, skills, output, timeout, budgets, selection_policy=...).run(idea, method_spec=...)
  for stage in [initial_impl, baseline_tuning, creative_research, ablation_and_plotting]:
    BestFirstTreeSearch.select(force_draft)
      ├─ draft / debug / improve（支持 best_first 与 ucb_explore）
      ├─ creative_research 达标前禁止 stop_stage 提前退出
      └─ sandbox.execute(...)  → 清理旧节点目录 + 无密钥子进程运行 + 指标契约与 PNG 分辨率校验
    阶段结束检查：
      ├─ initial_drafts_failed 剪枝
      └─ creative_research 增益门禁（gain > 0 或 >= min_delta）
  复制冠军 results.json 与 figures/*.png，plotting.plot_tree() 生成 figures/search_tree.png
  写出 bfts_tree.json、scripts/exp_n00*.py、executions/n00*/
```

### 5. 确定性统计复算与结果分析（`analysis`）
```text
summarize(results)       → 纯 Python 精确计算主指标增益、消融差距与 recorded_values 数字白名单
analyze_results(...)     → LLM 深度解读 + 正则数字白名单校验 → analysis.json
```

### 6. 七章节串联写作（`writing`）
```text
WriteupAgent.write(...)
  ├─ 依次撰写 7 章（Related Work / Method 保留 3000 字 PDF 摘录）
  ├─ _validate_prose(...)  → 校验 cite_key 白名单，兼容 text/revised_text/content
  └─ _export()             → 安装 ICLR 2025 样式，导出 paper.md、paper.tex、references.bib
```

### 7. 双轮三视角审稿、VLM 闭环与 PDF 编译（`review`）
```text
ReviewerAgent.review(..., round_number=1)
  ├─ 3 视角独立初审 (methodology / novelty / clarity) + _meta_review + enforce_decision_gate
  ├─ 可选 VLM visual_review → 检出的图表问题自动并入 Weaknesses
  └─ 写出 review/review_v1.json
WriteupAgent.refine(..., round_number=1)               → review/draft.md、review/revision_diff.json
ReviewerAgent.review(..., round_number=2, ensemble=review_ensemble_round2)
  └─ 默认同样三视角集成 + enforce_decision_gate        → review/review_v2.json
若未 Clean Accept 且仍有 Weaknesses → 第 2 轮 refine   → review/draft_v2.md、review/revision_diff_v2.json
硬拒稿阻断 PDF 编译 (needs_revision)；否则 WriteupAgent.compile()（中文 xelatex / 英文 pdflatex，失败最多自动修 2 轮）→ paper.pdf、pdf_status.json
```

---

## 三、全程可观测与审计账本

| 文件 | 用途 |
|---|---|
| `run_summary.json` | 阶段完成度、主指标、Champion、审稿结论、质量门禁与 PDF 编译状态 |
| `events.jsonl` | 增量推理与执行事件流（驱动 Web 控制台终端） |
| `llm_calls.jsonl` | 每次调用的 stage、usage、耗时与 `budget_exceeded` 拦截记录 |
| `rail_trace.jsonl` | openJiuwen `JiuwenRailGuard` 消息冻结 SHA-256 哈希与预算审计轨迹 |
| `skill_loads.jsonl` | 每次阶段技能书加载记录 |
