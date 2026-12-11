# 核心创新点（innovation）

- 对应版本：JiuwenSwarm `main` 分支（最新全量升级版）
- 原则：只记录已在源码中落地并通过自动化测试或真实端到端实跑验证的能力
- 自动化验证：`python -m pytest -q` → **95 passed**

---

## 一、四子阶段渐进式树搜索（Progressive BFTS）与双策略调度

实验阶段不是一次性盲写代码，而是拆为四个递进关卡：`initial_impl → baseline_tuning → creative_research → ablation_and_plotting`：
- **显式三算子调度**：每关由 `BestFirstTreeSearch.select()` 在 `draft`（铺设并行分支）、`debug`（带源码与 `stderr` 定点修 Bug）、`improve`（择优迭代进化）之间确定性切换；
- **`Best-First` 与 `UCB` 双策略切换**：默认最优优先快速收敛；可选切换 `ucb_explore`，通过阶段内 Min-Max 归一化得分 + 访问次数衰减探索项 $\tilde{v}_i + 0.5\sqrt{\ln(N+1)/(n_i+1)}$ 跳出局部死磕；
- **全量超参数控制台可调**：支持 `quick`（9 节点）/ `standard`（22 节点）/ `deep`（30 节点）三档预设及逐子阶段自定义，且受 `apply_preset(..., overwrite=False)` 保护不被覆盖；
- **防饱和与防偷懒早停**：前两关约束基线难度校准在非饱和区间，第 3 关在满足增益门禁前禁止模型提前 `stop_stage` 退出。

## 二、多源中英文文献精读与上下文预算裁剪

- **三源联合检索**：支持 `arXiv`、`OpenAlex 国际`、`OpenAlex 中文学术库` 及本地 `.json`/`.xml`/`.bib` 导入，按 DOI / arXiv ID / 规范化标题跨源去重；
- **真实 PDF 全文摘录**：自动下载高排名 arXiv PDF 并通过 `pymupdf`/`pypdf` 提取正文（篇数与字数均可在控制台配置），在 `Related Work` 与 `Method` 写作中保留 3000 字核心正文摘录；
- **受保护文献去噪与提示词裁剪**：阶段 2 剔除低相关噪声时强制保护选题已引用文献；阶段 1 针对 `candidate_ideas` / `novelty_search` / `novelty_reflection` 做优先级裁剪，降低约 4–5 倍无效 Token 消耗。

## 三、七道程序级科学门禁与防幻觉白名单

| 门禁 / 白名单 | 触发条件与校验机制 | 源码位置 |
|---|---|---|
| 选题准入门禁 | 3 候选 PK 后最高总分 < 18 拒绝立项 | `sci_agent/ideation.py` |
| 引用键白名单 | 选题与 7 章写作严查所有 `\cite{}` 键必须来自真实文献池 | `ideation.py` / `writeup.py` |
| 沙箱指标契约 | 独立无密钥子进程实跑，严禁偷改主指标名/方向/协议，校验 PNG 魔数与 ≥1200×700 分辨率 | `sci_agent/sandbox.py` |
| 探针与增益剪枝 | `probe_decision=no_go` 立即止损；`creative_research` 必须严格打赢调优基线（默认 `gain > 0`，支持显式 `min_delta`） | `sci_agent/bfts.py` |
| 数字白名单防幻觉 | 纯 Python 复算全部实测统计值，正则核对分析文本中每个小数与百分比，杜绝口算编数字 | `sci_agent/analysis.py` |
| 双轮三视角审稿与 VLM 闭环 | 初审与复审默认均启用 `methodology`/`novelty`/`clarity` 三视角集成 + 元审稿；VLM 视觉审图问题自动并入修订清单 | `sci_agent/reviewer.py` |
| 程序级裁决门禁 | `Overall < 6` 或任一维度 `< 2` 时，程序强制覆写模型误判的 `Accept`；硬拒稿拦截 PDF 编译 | `sci_agent/reviewer.py` / `orchestrator.py` |

## 四、中英文双语自适应与自动编译 PDF

- 自动识别中文/英文主题，无缝切换中英文检索库、中文字体 `matplotlib` 配置、中文 7 章学术结构与 `xelatex` 编译，或英文官方 ICLR 2025 模板与 `pdflatex` 编译；
- 编译报错时自动将日志回传模型最多执行 2 轮 `repair_latex` 自动修复；实测中英文真实端到端均已零报错产出正式 `paper.pdf`（中文 12 页 / 英文 10 页）。

## 五、科研实验台（Web Console）与 openJiuwen 底座留痕

- **零前端构建依赖的科研实验台**：内置 4 张核心 KPI 仪表盘、5 阶段顺序导航、BFTS 搜索树拓扑图预览、节点源码/Diff 对比、在线 PDF 预览、人机协同暂停/追加/断点续跑/定向修订与安全 ZIP 导出；
- **openJiuwen 护栏留痕**：每次 LLM 调用均经 `JiuwenRailGuard` 记录消息冻结 SHA-256 哈希与预算审计至 `rail_trace.jsonl`，与 `llm_calls.jsonl`、`events.jsonl` 形成完整可审计证据链。
