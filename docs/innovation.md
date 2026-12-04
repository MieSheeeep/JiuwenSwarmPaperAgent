# 系统与方法创新点说明（Innovation）

本项目围绕「如何让科研论文自动生成 Agent 在**高可信、低消耗、跨主题可审计**的工程约束下稳定运行」展开，核心创新分为四个层面（所有机制均已在源码中落地并通过自动化回归测试验证）：

---

## 1. Agent 记忆引擎与上下文工程：双时间版本化记忆 + 原子冲突保留 Rail
* **痛点**：长程 Agent 对话中事实会更新、迟到（旧事实晚于新事实被系统观测到）、产生未决冲突或被删除；普通关键词/BM25/滑窗检索会把过时或未来事实混入上下文，或在上下文截断时悄悄丢弃冲突的一方，诱发下游模型编造结论。
* **设计**：在 JiuwenSwarm Harness 中实现 `VersionedMemoryStore` 与 `VersionedMemoryRail`，严格区分 `valid_at`（事实生效时间）与 `observed_at`（系统获知时间），并将同一最大 `valid_at` 下的竞争值与删除墓碑（tombstone）打包为**不可分割的原子冲突组**进行预算装包。
* **实证验证**（`python -m research generate --study agent_memory`）：在 144 个留出双时间 Agent 记忆任务、3,024 组评测条件上，预算 256 proxy tokens 下 `versioned` 策略实现 **1.0000 可采纳精确召回、1.0000 冲突保留率、0.0000 过时事实泄露率**，且仅消耗全量历史的极小上下文比例；而 BM25、去掉生效时间（`no_time`）或去掉原子冲突保留（`no_conflict`）均出现显著召回下滑或冲突丢失。

## 2. 精确传输护栏 Rail（`FrozenMessagesRail`）与强预算账本
* **痛点**：科研评测中若底层 Agent 框架隐式改写提示词、静默重试或吞掉失败调用的账单，会导致实验对比失真与 Token 失控。
* **设计**：
  * `FrozenMessagesRail` 在传输前核对最终发往模型的消息列表与预备消息完全一致，禁止未授权工具调用与隐式二次调用，并在响应返回瞬间同步落盘账单；
  * `ModelGateway` + `UsdBudgetGuard` 实现请求前落盘预约、响应后结算、未知消耗 fail-closed 拦截，并区分严格墙钟（`strict`）与支持跨小时断点续跑的活跃耗时（`active`）模式；
  * 对提示词注入的第三方出版规范实施受控压缩（`SkillPack._condense`），在逐字节验证 SHA-256 的前提下大幅降低单次调用系统提示 Token 消耗。

## 3. 全链路契约状态机：前门准入 + 事中探针早停 + 实验级深修规划
* **前门准入（`TopicTournament` + `TopicGate` + `routing.py`）**：对多个候选课题量化评估方法增量、可行性与基线压制风险；对超出已注册执行器能力边界的课题，显式停在 `implementation_required` 并输出可执行规格书 `method_program.json`，绝不编造实验数据。
* **事前验收与事中止损（`StructuredAcceptance` + `PilotGate`）**：在实验前锁定核心指标、方向、最小效应量与池外基线压制红线；开发集探针根据实测差距输出三态决策（`go` / `pivot` / `no_go`），在劣势方案进入全量实验前提前剪枝止损（在特征缺失研究中实测探针仅耗 8,531 Token 即阻断劣势方案）。
* **隔离冷审与深修闭环（`cold_review` + `ConferenceReviewPanel` + `DeepRevisionManager`）**：冷审与会议审稿面板严格剥离写作历史与测试集真值，按审稿缺陷自动区分「文字修订（支持全部 10 个章节）」与「实验增补（基线/消融/多种子）」。

## 4. 四层自动化出版质检与离线-在线双模可复现架构
* **四层只读质检引擎（`research/workflow/verification.py`）**：
  * **L1 证据与统计一致性**：校验 `analysis_register.json` 结构，并扫描 `paper.md` 与 `paper.tex` 中每一个数字，确保孤立未登记数字为 **0**（`orphan_count == 0`）；
  * **L2 摘要质量**：检查单段结构、150–200 词范围与 AI 腔特征；
  * **L3 审稿合规**：校验审稿报告 Schema 与上下文隔离元数据（`writing_history` 排除记录）；
  * **L4 出版源码与 PDF 审计**：按 ICLR 2026 匿名投稿配置执行 `audit_tex.py`（及可选 `audit_pdf.py`）。
* **跨平台工程可用性**：`latex_utils.py` 自动适配 Linux TeX Live 与 Windows MiKTeX，安全处理 Unicode 数学符号与行内公式，确保评测机跨平台稳定复现。

---

## 边界与诚实声明

本项目的创新定位为**可审计的多智能体科研工程架构与 Harness 扩展**。摘要级文献阅读不能独立证明全局学术新颖性；离线确定性基准不替代真实大规模在线实验与第三方外部同行评审。
