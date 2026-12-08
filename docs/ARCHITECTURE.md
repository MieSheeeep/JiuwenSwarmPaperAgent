# The AI Scientist-v2 渐进式树搜索轻量复现

项目沿用论文的初步可行性、超参调优、研究方案执行和消融四个实验阶段。运行入口将四个实验子阶段放在“构思 → 实验 → 写作 → 评审”的流水线中。Sakana AI 的官方实现支持并行树分支和更丰富的实验管理，本项目采用串行执行、显式 Draft / Debug / Improve 调度与统一产物契约。[原论文 §3.2](https://arxiv.org/abs/2504.08066) · [官方代码](https://github.com/SakanaAI/AI-Scientist-v2)

## Stage 1 Ideation

`IdeationAgent` 先请求两到三组 arXiv 查询词，导出首轮论文和 BibTeX，再生成三个可检验的候选。每个候选有一次面向相似机制的补充检索，按 arXiv ID 合并元数据。反思引用真实检索键，以 Interestingness、Feasibility、Novelty 三项整数评分求和排序，同分优先 Novelty。文件模式复用提供的文献，离线默认使用随附书目。检索过程、查询表达式和命中记录写入 `literature/search.json`。

## Stage 2 Progressive BFTS

| 子阶段 | 种子 | 目标 |
| --- | --- | --- |
| 2.1 `initial_impl` | 无父节点 | 建立可运行的初始基线 |
| 2.2 `baseline_tuning` | 初始实现胜出节点 | 比较同协议下的基线配置 |
| 2.3 `creative_research` | 基线调优胜出节点 | 实现并演化候选方案的核心机制 |
| 2.4 `ablation_and_plotting` | 创新研究胜出节点 | 冻结胜出方案后执行组件消融 |

`BestFirstTreeSearch` 先补齐初始 Draft 分支，再修复深度未达上限的 buggy 叶节点，随后从当前子阶段所有成功节点选最优者执行 Improve。并列按节点创建顺序选择。若无可修复分支或成功节点，剩余预算用于新 Draft。每次 Debug 生成独立子节点，保留失败脚本及标准错误。Improve 请求可返回 `stop_stage`。阶段预算由 `StageBudget(max_steps, num_drafts, max_debug_depth)` 定义，可通过 `ExperimentManager(..., budgets={...})` 覆盖。

执行器验证主指标名称、方向、协议和有限数值。各节点有独立工作目录、代码 SHA-256、父节点 Diff 和标准输出及错误日志。消融阶段要求两张有效 PNG 及消融表，控制器额外绘制全树 PNG。每阶段晋级胜出节点，`bfts_tree.json` 记录全部谱系、各阶段胜出节点和最终祖先路径。

## Stage 3 Writeup

`WriteupAgent` 使用获选 Idea、真实书目、搜索晋级路径、结果表和图表生成七章匿名稿件。渲染器在 Markdown 与 LaTeX 中复用相同段落，按实际结果生成表格、图引用和 BibTeX。LaTeX 采用可独立编译的双栏模板，保留数学表达式和校验过的引用键。启用 PDF 时在最终修订后运行 pdflatex → BibTeX → 两次 pdflatex，失败日志用于最多两次格式修复。

## Stage 4 ICLR Review

`ReviewerAgent` 在初审发起 methodology、novelty 和 clarity 三个独立请求。每个请求读取稿件、文献、实测结果和图表清单。程序对各维度评分取均值，并按章节及问题去重修订建议。元审稿模型根据初审意见和均分给出裁决，`review/review_v1.json` 保留原始 `panel` 和汇总 `meta`。配置视觉模型的在线运行会额外提交 PNG 图表用于检查标注和可读性。

写作代理按审稿意见修订涉及的章节，记录前后 SHA-256、稿件 Diff 和分章 Diff。复审请求基于修订稿及其证据独立打分，保存为 `review/review_v2.json`。

## 运行与审计

`JiuwenRailGuard` 在模型调用前后核对消息 SHA-256，复用 `upstream_jiuwen_rails/common/` 的上下文选择和版本记忆。
有兼容 SDK 时，审计上下文运行 `ContextBudgetRail`、`VersionedMemoryRail`，文本消息还运行 `FrozenMessagesRail`。
无 SDK 时直接执行纯 Python 逻辑。上下文预算按 UTF-8 字节估算，用于计量，HTTP 消息保持原样。
`rail_trace.jsonl` 记录前后事件及服务端用量，`llm_calls.jsonl` 的 `rail_guard` 用相同调用 ID 对应。

CLI 和回环地址 Web 控制台共用编排器。`OpenAICompatibleLLM` 每次调用构造新消息并记录模型、状态及服务端用量。`OfflineMockLLM` 用同一接口驱动真实 Python 实验，采用成对合成排序案例和可观测质量分层。这个基准用于重演工作流，复用案例进行选择和评估，因此分数属于探索性结果。节点执行环境剥离模型凭据，文件与网络访问边界由操作系统权限提供。
