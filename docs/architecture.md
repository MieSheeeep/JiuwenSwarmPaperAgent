# 系统架构设计（Architecture）

本项目 **JiuwenSwarmPaperAgent** 面向 CCF BDCI × 华为 openJiuwen「基于 JiuwenSwarm 的 Agent 科研论文自动生成」赛题，围绕 **证据可追溯、多阶段契约编排、预算硬护栏、隔离冷审与四层出版质检** 五项工程原则构建。

---

## 一、总体分层架构

```mermaid
flowchart TD
    U[用户输入: 研究方向 / 文献包 / 预算与约束] --> T[选题锦标赛 TopicTournament & TopicGate]
    T --> R[可执行路由 routing.py]
    R -->|agent_memory / pilot_pruning / missingness / digits / generic| W[11 阶段状态机 Workflow Engine]
    R -->|超出已注册执行器| M[implementation_required: 输出 method_program.json 绝不伪造]

    subgraph FSM[11 阶段契约状态机 research/workflow/engine.py]
        S1[topic] --> S2[literature] --> S3[question] --> S4[design + StructuredAcceptance]
        S4 --> S5[implementation] --> S6[pilot + PilotGate go/pivot/no_go]
        S6 -->|go| S7[experiment] --> S8[analysis + Metric/Claim Register]
        S6 -->|pivot| S4
        S6 -->|no_go| PRUNE[pruned 早停止损 / Auto-Fallback]
        S8 --> S9[writing] --> S10[review: ColdReview + ConferencePanel + DeepRevision]
        S10 -->|revise| S9
        S10 -->|accept| S11[export: LaTeX + 4-Layer Verification + Delivery ZIP]
    end

    W --> FSM
    subgraph HARNESS[openJiuwen / JiuwenSwarm 扩展与基础设施]
        H1[ContextBudgetRail]
        H2[VersionedMemoryRail]
        H3[FrozenMessagesRail]
        H4[skills/jiuwenswarm-paper-agent Team Skill]
        H5[ModelGateway / OpenAICompatibleGateway / UsdBudgetGuard]
    end
    FSM --- HARNESS
```

---

## 二、核心模块与职责边界

| 模块层 | 代码路径 | 核心职责 |
|---|---|---|
| **端到端生成主干** | `research/paper_agent.py`、`research/__main__.py` | 统一提供 `generate`（离线/真模型双模、`--use-sdk`、四层质检）与 `doctor` 运行环境自检 |
| **多主题路由与执行器** | `research/workflow/routing.py`、`agent_memory_study.py`、`pilot_pruning_study.py`、`missingness_study.py`、`digits_study.py`、`qa_adapter.py` | 覆盖 Agent 记忆与上下文预算（`agent_memory`，直接评测 `VersionedMemoryStore`）、Pilot 剪枝决策成本审计（`pilot_pruning`）等已注册执行器；未覆盖主题阻断于 `implementation_required` |
| **11 阶段状态机与门禁** | `research/workflow/engine.py`、`gates.py`、`acceptance.py`、`tournament.py`、`deep_revision.py` | 管理阶段顺序、SHA-256 产物依赖链、`StructuredAcceptance` 事前验收、`TopicGate` 准入、`PilotGate` 三态早停、`DeepRevisionManager` 修订规划、暂停/恢复与中断对账 |
| **模型网关与预算护栏** | `research/model_gateway.py`、`llm_gateway.py`、`spend_reservation.py`、`agent_invocation.py` | 持久化脱敏调用账本（`llm_calls.jsonl` / `calls.jsonl`）、单次调用预约-结算、Token/USD/活跃墙钟上限控制；支持 `--use-sdk` 经 `openjiuwen.ReActAgent + FrozenMessagesRail` 执行 |
| **评审与四层出版质检** | `research/workflow/cold_review.py`、`conference_review.py`、`verification.py` | 上下文隔离冷审（排除写作过程历史）、领域中立顶会 4 维审稿面板（已做数据投影防真值泄露）、以及 L1 证据与孤立数字检查 / L2 摘要质量 / L3 审稿合规 / L4 TeX & PDF 出版审计 |
| **跨平台排版与交付** | `research/workflow/latex_utils.py`、`services.py`、`delivery.py` | 自动识别 TeX Live 与 MiKTeX（避免 `-disable-installer` 跨平台失败）、安全处理 Unicode 与行内公式、按赛题目录约定导出可校验 ZIP 交付包 |
| **JiuwenSwarm 原生 Skill 与工作台** | `skills/jiuwenswarm-paper-agent/`、`workbench/`、`frontend/` | 提供 JiuwenSwarm Team 模式 `SKILL.md` + `team_config.yaml` 多角色编排规范，以及只读本地中文可视化工作台 |

---

## 三、数据流与防幻觉设计

1. **哈希强绑定链**：`Workflow` 每完成一个阶段写入独立 JSON 产物并计算 SHA-256，下游阶段记录全部前序哈希；`experiment` 绑定冻结的 `design` 哈希，`writing` 绑定当前 `analysis` 哈希，篡改任一中间文件即刻停机拒绝恢复。
2. **证据台账驱动写作**：所有数值结论写入 `evidence/analysis_register.json` 与 `evidence/claim_register.json`，实模型写作模式严禁引入未在证据台账中出现的数字，L1 质检自动扫描 `paper.md` 与 `paper.tex` 的 `orphan_count`（要求为 0）。
3. **上下文隔离冷审**：冷审与会议审稿面板仅接收最终稿件与聚合后的证据台账，剥离写作过程对话、草稿历史及测试集真值标签。
4. **双模诚实降级**：离线模式零网络零费用可完全复现；`--enable-model` / `--use-sdk` 遇到缺 Key、SDK 未安装、网络超时或 `pdflatex` 缺失时，默认诚实降级并在 `generation_trace.json` 的 `fallback_reasons` 中逐条落盘，开启 `--strict-live` 则严格非 0 退出。
