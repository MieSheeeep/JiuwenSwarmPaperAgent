# 资源消耗与成本控制报告（Resource Report）

本报告汇总本项目历次真实运行与离线确定性运行的 API 调用、Token 消耗、本地耗时与成本控制设计。所有数字均直接对应本地账本与运行日志，不将 SDK 返回的零值成本字段等同于免费，也不伪造未实测账单。

---

## 一、多轮实验与论文生成全口径资源总账

| 运行轮次 / 课题 | 模型 / 模式 | API 调用数 | 已知总 Token | 本地/记录耗时 | 产物与账本来源 | 备注 |
|---|---|---:|---:|---:|---|---|
| **R1：长上下文配置选择基线（2026-10-08）** | `deepseek-flash`（DeepSeek API） | 131 | 114,297 | 55.1 s | `output/baseline/calls.jsonl`、`output/paper/calls.jsonl` | 含冒烟 5 次（4,241）、主实验 120 次（101,768，含缓存 3,328）、二次验证 5 次（4,236）、写作 1 次（4,052） |
| **R2：Agent 记忆引擎全面升级（2026-11-06）** | `deepseek-flash` + `Pro` | 3,688 | 2,331,472 | 本地批量执行 | `output/review_upgrade_20261106/`（见 `extras/process_logs/dated/research_upgrade_release_20261106.md`） | 2,770 回答条件 + 850 语义判断 + 17 写作；另有 3 次响应前失败留有 30,000 Token 保守准入预留 |
| **R3：统一框架 Flash 技能写作与冷审（2026-11-07）** | `deepseek-flash` | 12（新写作/冷审） | 275,319 | 本地执行 | `extras/process_logs/dated/framework_skills_flash_run_20261107.md` | 复用上一轮 138 次实验回答（106,291 Token），新项目 12 次调用涵盖提纲、正文、5+1 冷审与修订 |
| **R4：手写数字抗干扰拒答研究（2026-11-07）** | 本地 CPU 训练 + `deepseek-flash` | 6 | 84,129 | 本地 CPU 2 线程 | `extras/process_logs/dated/digits_reliability_run_20261107.md` | 5 个 MLP 从头训练零 API 消耗；文献/写作/审查共 6 次调用，低于 100,000 Token 预算上限 |
| **R5：特征缺失 PilotGate 早停止损实测（2026-11-08）** | 本地 CPU + `deepseek-flash` | 12 | 8,531 | ~25 s | `extras/legacy_nov2026/第6组项目汇报逐页讲稿_终版_20261108.md` | 探针检测候选被 `HistGradientBoosting` 压制，触发 `no_go / pruned`，相对 100,000 Token 预估全量上限节约约 91.5% 预算 |
| **R6：Pilot 剪枝与决策成本审计（4.9/10 送审稿，2026-11-08）** | 本地精确积分 + `deepseek-flash` | 17 | 436,410 | 本地 CPU | `docs/external_reviews/pilot_pruning_review_4.9.md` | 全口径含选题、写作与多轮审查（不仅计入单次写作 ~6,500 Token） |
| **R7：Agent 双时间记忆基准离线端到端（当前版本）** | 确定性离线执行器（可选 `--enable-model`） | 0（离线） | 0（离线） | ~1.5 s | `python -m research generate --study agent_memory` | 3,024 组评测条件 + 2 图 + ICLR TeX + 四层质检全通过（`PASS`）；开启 `--enable-model` 默认受 `--max-budget-usd 0.50` 护栏约束 |

### 与赛题参考标杆（FARS）对比
* 赛题参考标杆 FARS（Analemma）产出单篇短论文平均消耗约 **1.14 亿 Token、成本约 \$1,000、耗时约 2 小时 17 分钟**（依赖 160 卡集群）。
* 本项目通过确定性本地实验执行、事前 `PilotGate` 早停、受控 `SkillPack` 提示词压缩与美元/Token 预算护栏，将单篇真模型完整研究开销控制在 **8 万–44 万 Token（量级降低 2–3 个数量级）**，离线回归与复现开销为 **0 Token**。

---

## 二、源码中的资源与成本控制机制

1. **预约—结算—Fail-Closed 账本（`research/model_gateway.py`、`research/llm_gateway.py`、`research/spend_reservation.py`）**：
   * 每次模型请求前先在 `requests.jsonl` 持久化写入预约记录，再发起网络传输；响应到达立即 `fsync` 落盘真实 `usage`；
   * 若响应缺失合法 `usage` 或出现未对账异常，立即触发 `UnknownSpend` 阻断后续所有付费调用，绝不静默重试或按 0 记账；
   * `UsdBudgetGuard` 在 `OpenAICompatibleGateway` 与 `OpenJiuwenSDKGateway` 中强制执行 `--max-budget-usd`（默认 `$0.50`）上限。
2. **断点续跑与活跃墙钟预算（`wall_clock_mode='active'`）**：
   * `Workflow` 在阶段边界支持 `pause` / `resume`，已完成阶段按哈希复用不重复调用模型；
   * `JiuwenBackend` 使用活跃耗时模式统计 `wall_seconds`，避免暂停超过 1 小时后复跑误触发超时锁死。
3. **提示词瘦身与审稿输入投影**：
   * `SkillPack._condense` 在逐字节校验上游技能哈希后自动精简冗长说明，单次系统提示输入 Token 压缩约 50%；
   * `conference_review.py` 的 `_project_review_material` 仅向审稿人投递稿件、协议与汇总指标，剔除原始大体积结果明细行与数据集真值标签，既防泄露又压降审稿 Token 消耗。
4. **事前止损（`PilotGate`）**：
   * 通过 `StructuredAcceptance` 事前设定最小效应量与池外基线压制红线，劣势课题在开发集探针阶段即触发 `no_go` 剪枝，避免进入昂贵的全量主实验与写作循环。
