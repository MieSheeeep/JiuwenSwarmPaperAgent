# Sci Agent 架构

~~~text
一句话主题
   → Researcher → 文献记录、综述矩阵、研究提案
   → Experimenter → v1、失败诊断、v2、获选结果和图
   → Writer & Reviewer → 分章草稿、独立冷审、修订终稿
~~~

`orchestrator.py` 负责模块衔接和状态落盘。CLI 与仅绑定到回环地址的标准库 HTTP 控制台共用同一入口。控制台通过读取 run 目录展示产物，运行中的失败会出现在 `run_summary.json`。

## 1. Researcher

`literature.py` 将 2–3 组检索概念编译成 arXiv 查询，同组概念取交集，组间取并集。Atom 结果按相关性排序，同一 arXiv ID 的多个版本合并，默认保留前 10 篇，数量不足时按实际结果记录。标题、作者、年份、摘要及 URL 来自响应。引用键在规范化后固定，并用于导出的 `references.bib`。

`researcher.py` 加载 `literature_and_ideation.md`，用每篇实际摘要制作方法与局限矩阵，归纳空白，比较 2–3 个候选方法，再写出含研究问题、假设、方法、基线、消融和指标的 `proposal.json`。检索来源会记录为 `arxiv`、`file` 或 `offline_fixture`。

## 2. Experimenter

`experimenter.py` 加载 `experiment_coding.md`，请求模型返回完整 Python 代码。每一次执行在新目录使用当前 Python 的 `-E -P` 参数运行，保留 `APPDATA`、`USERPROFILE` 和 `HOME` 等用户环境变量以兼容用户级安装。模型凭据没有进入子进程环境。目录与环境隔离适用于进程执行管理。任何文件或网络访问限制由操作系统权限决定。

脚本须生成以下产物。

| 产物 | 契约 |
| --- | --- |
| `results.json` | `main_table` 和 `ablation_table` 是标量对象行数组。另有 `failure_analysis` 和 `primary_metric`。 |
| `primary_metric` | 含 `name`、`direction`（`max` 或 `min`）、有限数值 `value`。提示词要求提供两代共用的协议标识 `benchmark`。 |
| `figures/*.png` | 至少一张有效 PNG，文件名使用 ASCII 字母、数字、点、连字符或下划线。 |

超时、进程报错或产物校验失败会触发 Debug，最多两次。每次运行会保存源码快照、标准输出、标准错误和退出码。v1 完成后，`failure_diagnosis.md` 指导模型依据实测失败描述提出具体改进，v2 复用实验条件与比较协议。

`tree.py` 保存父子关系、源码哈希、统一 Diff、诊断内容和每轮指标。主指标名称、方向和协议标识须一致，v2 严格改善主指标才获选。v2 运行失败、指标不可比或表现持平时保留 v1。获选的 `results.json` 和图被复制到 run 根目录供写作。

## 3. Writer & Reviewer

`writer.py` 加载 `academic_writing.md` 并逐章调用模型，使用供应文献的引用键和获选实验结果作依据。渲染器从结果行和图文件生成表图，和正文一起输出 Markdown 及双栏 LaTeX。

`cold_review.md` 定义审稿维度与定向意见格式。一次独立的模型请求只携带草稿全文、论文记录及获选结果。Writer 按意见修订指定章节，并保存初稿、修订前后 SHA-256、完整 Diff 和分章节 Diff。

## 离线演练与验证

`OfflineMockLLM` 接受与真实模型后端相同的输入和输出契约。离线实验以可复现的合成证据选择模拟提供实际数据、对照、消融及两张图，检索语料与实验的来源均在产物中说明。真实模型运行可以提出主题特定的实验，能支持的结论取决于数据、基线和实验协议。

测试覆盖 Atom 请求及解析、去重、BibTeX、文件注入、任意主题 CLI、实验契约校验、自动 Debug、v1 → v2、比较规则、图表、论文引用、冷审上下文和 HTTP 入口。
