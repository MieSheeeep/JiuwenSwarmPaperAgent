# 资源报告（resource_report）

- 基线：`main@9470a01c` + 闭环门禁整改（`ba640b9`）
- 数据来源：`runs/demo_adaptive_context/llm_calls.jsonl`、`bfts_tree.json`、
  `results.json`、`run_summary.json` 与本地测试执行记录
- 同步示例：`examples/demo_adaptive_context/`（提交 `8627aa5`）

---

## 一、运行资源

| 项目 | 值 |
|---|---|
| 运行目录 | `runs/demo_adaptive_context`（示例副本 541KB） |
| 模式 | offline（`OfflineMockLLM`） |
| 阶段数 | 4（initial_impl / baseline_tuning / creative_research / ablation_and_plotting） |
| BFTS 节点 | 10，全部 `complete` |
| 实验脚本 | 10 个（`scripts/exp_n001.py` ～ `exp_n010.py`） |
| 图表 | `comparison.png`、`ablation.png`、`search_tree.png` |
| 主指标 | mean top-k recall = 0.705（direction=max） |
| 主表行数 | 4 |
| 消融表行数 | 3 |

## 二、LLM 调用账本

总调用 **33 次**，按 stage 分布：

| stage | 次数 |
|---|---:|
| `search_terms` | 1 |
| `candidate_ideas` | 1 |
| `novelty_search` | 3 |
| `novelty_reflection` | 3 |
| `experiment_draft` | 6 |
| `experiment_debug` | 1 |
| `experiment_improve` | 4 |
| `write_section` | 7 |
| `cold_review_methodology` | 1 |
| `cold_review_novelty` | 1 |
| `cold_review_clarity` | 1 |
| `meta_review` | 1 |
| `revise_section` | 2 |
| `cold_review` | 1 |

**Token 统计**：本次为离线 mock，服务端 `usage` 为 `None`，
因此 `total_tokens`/`prompt_tokens`/`completion_tokens` 均为 0。
预算门禁仍按**调用次数**生效；live 模式会累计 `usage.total_tokens`。

## 三、测试资源

| 项目 | 值 |
|---|---|
| 测试命令 | `python -m pytest -v --tb=short` |
| 结果 | 47 passed |
| 耗时 | 44.42s（含 web console 用例） |
| 原有测试 | 21 项，未改动核心断言 |
| 新增门禁测试 | 26 项（`sci_tests/test_gates_and_budget.py`） |
| 环境自检 | `python -m sci_agent doctor` → exit 0 |
| 覆盖率 | 83%（`coverage run --source=sci_agent`，未新增依赖） |

模块覆盖率（最近一次采集）：

| 模块 | 覆盖率 |
|---|---:|
| `orchestrator.py` | 96% |
| `config.py` | 95% |
| `bfts.py` | 90% |
| `writeup.py` | 90% |
| `llm.py` | 87% |
| `reviewer.py` | 83% |
| `ideation.py` | 82% |
| 全包 | 83% |

## 四、环境依赖

```text
Python 3.12.10
numpy / scipy / scikit-learn / matplotlib / pytest
```

`requirements.txt` 未改动，未引入未声明的新第三方依赖。
LaTeX 编译为可选能力：本机无 TeX 工具时返回 `tool_unavailable` 并只报告实际缺失的工具。

## 五、磁盘与仓库

| 项目 | 值 |
|---|---|
| 示例产物 | 73 文件 / 541KB |
| 仓库工作树 | 50 个 tracked 文件（不含示例与运行产物） |
| 运行产物 | `runs/` 被 `.gitignore` 排除 |

## 六、成本边界

- 离线运行零费用、零网络
- live 模式每调用一次计入 `spent_calls`，并按 `usage.total_tokens` 计入 `spent_tokens`
- `--max-llm-calls` / `--max-total-tokens` 可在超限前阻断
- 超限事件写入 `llm_calls.jsonl`，`status="budget_exceeded"`