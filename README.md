# JiuwenSwarmPaperAgent

基于 JiuwenSwarm 的科研论文自动生成系统：离线可复现主干 → 可选真实 LLM 写作 → 上下文隔离冷审 → 四层出版质检。仓库按「核心项目 / 测试套件 / 无关归档」三分层组织。

## 一、三分层目录导览

| 层级 | 目录/文件 | 内容 | 运行边界 |
|---|---|---|---|
| **核心可运行项目** | `research/` | 11 阶段状态机、文献路由、实验执行器、写作、冷审、四层质检 | 参与全部生成链路 |
| | `baseline/` | 模型配置读取、token 计数等基础运行时 | 参与运行 |
| | `datasets/` | 离线数据缓存（`pilot_pruning/*.npz`） | 零网络复现依赖 |
| | `frontend/`、`workbench/` | 本地中文工作台（只读查看实验与论文） | 不产生 API 消耗 |
| | `scripts/` | 8 个核心运行与环境脚本（生成、研究、启动、上游准备） | 可执行 |
| | `sources/` | 文献清单与阅读笔记 | 数据输入 |
| | `upstream/` | 固定版本上游子模块 | 框架贡献基准 |
| | `upstream_jiuwen_rails/` | 上游 Rail 文件的离线扁平副本 | submodule 缺失时兜底 |
| | `output/` | 冻结证据与运行产物（`output/runs/` 不入库） | 只读证据 + 本地运行 |
| **自动化测试套件** | `tests/`、`pytest.ini` | `offline_core` 47 项 + `e2e_offline` 2 项，共 49 项 | 独立命令运行，不依赖外部服务 |
| **项目无关及历史归档** | `extras/ppt_tooling/` | `ppt-master` 工具链与课程 PPT/Word 生成脚本 | 不参与运行与测试 |
| | `extras/legacy_group14/` | 第 14 组历史旧组号材料 | 仅存档 |
| | `extras/process_logs/` | 阶段日志、`superpowers/`、讲稿草稿、其他历史文档 | 仅存档 |

### `docs/` 保留策略

`docs/` 顶层只放核心技术文档与终版材料。以下文件虽不在核心白名单，但被 `research/` 代码硬编码引用，按红线**保持原位**：

| 文件 | 引用位置 |
|---|---|
| `external_benchmark_protocol.md` | `research/claim_revision.py` |
| `retrieval_upgrade.md` | `research/claim_revision.py` |
| `competition_optimization_scorecard.md` | `research/package_release.py` |
| `memory_release_20261016.md` | `research/package_release.py` |
| `research_system_v2_design.md` | `research/package_release.py` |
| `review_followup_20261016.md` | `research/package_release.py` |
| `research_upgrade_20261106.md` | `research/package_upgrade.py` 说明引用 |
| `innovation.md`、`module_call.md` | `research/workflow/delivery.py` 打包路径约定 |

## 二、快速复现

### 0. 前置

Python 3.12。安装依赖：

```bash
python -m pip install -r requirements-baseline.txt
```

### 1. 运行环境自检

```bash
python -m research doctor
```

输出 `python`、`openjiuwen`、`api`（缺少 Key 时返回 `missing_api_key`）、`pdflatex` 的 JSON 能力报告。

### 2. 离线生成一篇论文（pilot_pruning，零外部依赖）

```bash
python -m research generate --study pilot_pruning \
  --literature-file tests/fixtures/sample_literature_pack.json \
  --output-dir output/runs/demo_offline
```

产物包含 `paper.md`、`paper.tex`、图件、证据账本、冷审记录、`verification/verification_report.json` 与 `GENERATION_REPORT.md`。

### 3. digits 路由与安全门禁演示

```bash
python -m research generate --study digits \
  --literature-file tests/fixtures/sample_literature_pack.json \
  --output-dir output/runs/digits_offline
```

说明：`--study` 是路由偏好，实际执行器以生成的 `protocol.json` 为准。示例文献包候选命中 `pilot_pruning` 执行器；digits 专用实验需要自定义候选与数据，超出内置模板的候选会停在 `implementation_required` 并输出 `method_program.json`，不会伪造成果。

### 4. 接入真实大模型（DeepSeek / OpenAI）

PowerShell：

```powershell
$env:API_KEY = "sk-your-key"
$env:API_BASE_URL = "https://api.deepseek.com"
$env:MODEL_NAME = "deepseek-chat"
python -m research generate --study pilot_pruning --output-dir output/runs/demo_live --enable-model
```

bash：

```bash
export API_KEY="sk-your-key"
export API_BASE_URL="https://api.deepseek.com"
export MODEL_NAME="deepseek-chat"
python -m research generate --study pilot_pruning --output-dir output/runs/demo_live --enable-model
```

密钥只从运行期环境变量读取（`API_KEY` → `DEEPSEEK_API_KEY` → `OPENAI_API_KEY`）；默认预算护栏 `--max-budget-usd 0.50`；失败自动降级并在 `generation_trace.json` 记录 `fallback_reasons`，加 `--strict-live` 则立即非 0 退出。

### 5. 测试套件

```bash
python -m pytest -m "offline_core or e2e_offline" -q --tb=short
```

期望：**49 passed**。测试只使用本地数据与 `tests/fixtures/`，不访问网络、不调用模型。

### 6. 可选 PDF 编译

```bash
python -m research generate --study pilot_pruning \
  --literature-file tests/fixtures/sample_literature_pack.json \
  --output-dir output/runs/demo_pdf --compile-pdf
```

有 `pdflatex` 时产出 `paper.pdf` 并触发 PDF 审计；缺失或失败时保留 TeX/图件，日志写入 `verification/pdflatex_error.log`，`pdf_compile_mode=fallback_tex_only`。

### 7. 本地 Web 控制台（零外部依赖）

```bash
python -m research ui --port 8080
```

- 仅使用 Python 标准库与内嵌 HTML，不依赖 Node.js 或任何第三方框架。
- 浏览器自动打开；`--no-browser` 关闭自动打开，端口被占用时自动回退并打印实际地址。
- 提供环境自检、任务启动、11 阶段轨迹、四层质检看板与产物预览。

## 三、证据溯源与科学边界

| 证据 | 位置 | 来源 | 边界 |
|---|---|---|---|
| 现场实跑产物 | `output/runs/<run_id>/` | 本机一条 `generate` 命令生成，含证据账本与四层质检 | 不入库，可随时重跑；不代表外部评审 |
| 历史冻结高分证据 | `output/paper/`、`docs/external_reviews/` | 第三轮 8 页 ICLR 论文与 Stanford Agentic Reviewer 4.9/5.0 | 冻结只读，代表当时稿件；不代表录用或真实创新性 |
| 第三方质检技能包 | `research/skillpacks/open-research-skills/` | 上游开源技能包，只读子进程调用 | 不修改源码；校验器发现的真实问题必须修生成逻辑而非放宽规则 |

统一科学边界：

- 文献阅读为摘要/文档级，不能证明新颖性。
- 实证重放条件于有限基准预测，不代表总体真值。
- 离线模式不调用模型；`--enable-model` 可切换真实模型，失败按 `fallback_reasons` 诚实降级。
- 超出内置执行器的主题返回 `implementation_required`，不生成实验结果。

## 四、架构与文档

- 架构与阶段说明：[docs/architecture.md](docs/architecture.md)、[docs/research_framework.md](docs/research_framework.md)
- 文献到计划：[docs/literature_to_plan.md](docs/literature_to_plan.md)
- 技能包接入：[docs/open_research_skills_integration.md](docs/open_research_skills_integration.md)
- 快速使用手册：[docs/PAPER_AGENT_QUICKSTART.md](docs/PAPER_AGENT_QUICKSTART.md)

历史阶段日志、旧组号材料与课程 PPT 工具链统一存放于 `extras/`，不影响核心运行与测试。