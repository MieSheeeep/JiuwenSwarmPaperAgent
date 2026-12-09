# 创新点（innovation）

- 基线：`main@9470a01c` + 闭环门禁整改（`ba640b9`）
- 原则：只写已实现且被测试覆盖的能力，不写未合并的上游贡献
- 验证：`python -m pytest sci_tests -q` → 47 passed

---

## 一、阶段化 BFTS 与四段预算

实验不是一次性生成，而是四个阶段依次推进：
`initial_impl → baseline_tuning → creative_research → ablation_and_plotting`。

每个阶段有独立的 `StageBudget(max_steps, num_drafts, max_debug_depth)`，
节点级记录 `action`（draft/debug/improve）、`status`（ok/buggy/pruned）、
`primary_metric` 与代码哈希。阶段胜负者写入 `stage_winners`，
下游阶段以上游 winner 为 seed。

**与固定流水线的差别**：每一阶段都可能提前结束（预算耗尽、探针否决、增益不足），
而不是跑满所有步骤。

## 二、六道闭环门禁

| 门禁 | 触发条件 | 结果 | 位置 |
|---|---|---|---|
| 选题入场 | 最高分候选三项总分 < 18 | `ValueError`，不进入实验 | `ideation.py` |
| 指标契约 | `evaluation_metric.min_delta` 非非负有限数 | `ValueError` | `ideation.py` |
| 引用真实性 | `cite_keys` 全无效 | 重试 1 次，仍无效 `ValueError` | `ideation.py` |
| 探针剪枝 | `probe_decision=no_go` | `status="pruned"` + `RuntimeError` | `bfts.py` |
| 增益门禁 | creative 阶段相对 `baseline_tuning` 增益不足 | `status="pruned", reason="min_delta_not_met"` | `bfts.py` |
| 审稿裁决 | Overall < 6 或单项 < 2 却给 Accept | 程序覆写为 `Borderline reject` / `Reject` | `reviewer.py` |

审稿裁决会同时在 `review_v1.json` / `review_v2.json` 中留下
`llm_decision` 与 `gate_overridden: true`，保留模型原始判断。

## 三、双轮返修闭环

- 第 1 轮：3 视角独立审稿 → 元审稿 → 返修 → `draft.md`
- 第 2 轮：单视角复审 → 若仍有 weakness 且非 clean accept → 再返修 → `draft_v2.md`
- 两轮 diff 分开落盘（`revision_diff.json` / `revision_diff_v2.json`），可追溯

硬拒绝（含 `reject` 且不含 `borderline`）会阻断 PDF 编译，
输出 `pdf_status.json = {"status": "blocked_by_review"}` 与 `status="needs_revision"`。
`Borderline reject` 不阻断，保持 `status="complete"`（e2e 契约）。

## 四、证据绑定写作

- 每个引用键必须来自检索结果，写作阶段校验 `cite_keys`
- 图表路径必须真实存在且匹配 `figures/*.png`
- 数字必须来自 `results.json`，不是模型自拟
- LaTeX 转义补充 `≥ ≤ ± × ÷ ≈ ≠ → ← ↔ ∞ — –`
- 检测到 CJK 时优先 `xelatex`，避免中文论文编译失败

## 五、成本预算

`Config.max_llm_calls` / `max_total_tokens` 支持环境变量与 CLI 覆盖，
默认不限制以兼容旧用法。`OpenAICompatibleLLM` 累计调用次数与
服务端 `usage.total_tokens`，超限抛 `BudgetExceededError` 并写入
`llm_calls.jsonl`（`status="budget_exceeded"`）。
`review_figures` 不再吞掉预算异常。

## 六、可审计轨迹与降级

- `llm_calls.jsonl`：调用级账本
- `skill_loads.jsonl`：技能加载记录
- `rail_trace.jsonl`：消息冻结与护栏轨迹
- `run_summary.json`：阶段完成度、决策、质量门

`writing` 已完成且非 `strict` 时，后续失败降级为 `degraded` 并保留已完成阶段，
而不是整次运行丢失。

## 七、实测数据（`examples/demo_adaptive_context`）

| 指标 | 值 |
|---|---|
| 阶段 | initial_impl / baseline_tuning / creative_research / ablation_and_plotting |
| 节点 | 10（4 阶段全部 complete） |
| LLM 调用 | 33 次（离线 mock） |
| 主指标 | mean top-k recall = 0.705（max） |
| 主表 / 消融表 | 4 行 / 3 行 |
| 审稿 | Overall 5，`Borderline reject`，`quality_gate=borderline` |
| 稿件 | `paper.md` 92 行、`paper.tex` 104 行 |
| 测试 | 47 passed |

## 八、边界与未覆盖

- 离线模式使用 `OfflineMockLLM` 与合成基准，指标不代表真实泛化性能
- 上游 `openJiuwen/jiuwenswarm` PR 尚未提交，不宣称已合并
- `swarm-skill` 形态定义与团队配置待 PR 时补充
- 未做多机并发、分布式事务与真实沙箱隔离（子进程执行，非容器）