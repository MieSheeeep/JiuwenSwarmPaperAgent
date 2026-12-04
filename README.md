# JiuwenSwarmPaperAgent

基于华为 **openJiuwen / JiuwenSwarm** 的科研论文自动生成系统：支持 **Agent 记忆引擎与上下文预算（`agent_memory`）**、**Pilot 剪枝与决策成本审计（`pilot_pruning`）** 等多主题路由，覆盖「文献包/检索 → 选题锦标赛 → 事前验收协议 → 探针剪枝 → 确定性/模型实验 → 证据台账 → 离线/真模型写作 → 上下文隔离冷审 → 四层自动化出版质检 → ICLR 2026 交付导出」全链路。

---

## 一、核心目录导览

| 层级 | 目录/文件 | 内容 |
|---|---|---|
| **核心可运行项目** | `research/` | 11 阶段契约状态机、多主题路由、`paper_agent.py` 双模主干、冷审与顶会面板、四层质检、交付打包器 |
| | `skills/jiuwenswarm-paper-agent/` | 原生 JiuwenSwarm 科研 Team Skill（`SKILL.md` + `config/team_config.yaml`） |
| | `upstream_jiuwen_rails/` & `output/framework_contribution.patch` | 3 类 JiuwenSwarm Harness Rail 扩展（`ContextBudgetRail`、`VersionedMemoryRail`、`FrozenMessagesRail`）补丁与离线副本 |
| | `baseline/`、`datasets/`、`sources/` | 基础运行时、冻结离线数据缓存与文献参考资料 |
| | `workbench/`、`frontend/` | 本地中文可视化工作台（只读查看实验、账本与论文，不产生 API 消耗） |
| **官方赛题交付文档** | `docs/architecture.md`、`docs/module_call.md`、`docs/innovation.md` | 架构设计、openJiuwen 模块调用、核心创新点说明 |
| | `framework_contribution.md`、`resource_report.md`、`提交说明.md` | 框架贡献与 PR 指引、全口径资源总账、赛题提交目录与核对清单 |
| **自动化测试套件** | `tests/`、`pytest.ini` | 离线核心回归 + 跨主题端到端生成与四层质检测试（零网络、零费用） |
| **历史归档** | `extras/` | 历史阶段日志、旧组号材料与课程文档脚本（已清理 38MB 第三方 `ppt-master` 冗余资产） |

---

## 二、快速复现

### 1. 环境自检（零费用）
```bash
python -m research doctor --skip-api-probe
```

### 2. 一键离线生成 Agent 记忆与上下文预算论文（贴合赛题 Agent 方向，4 层质检全 PASS）
```bash
python -m research generate \
  --study agent_memory \
  --literature-file tests/fixtures/agent_memory_literature_pack.json \
  --output-dir output/runs/agent_memory_offline
```

### 3. 一键离线生成 Pilot 剪枝与决策成本审计论文（跨主题演示）
```bash
python -m research generate \
  --study pilot_pruning \
  --literature-file tests/fixtures/sample_literature_pack.json \
  --output-dir output/runs/pilot_pruning_offline
```

### 4. 运行选题锦标赛筛选（`TopicTournament` + `TopicGate`）
```bash
python -m research.workflow --project output/runs/tournament_demo tournament \
  --literature-file tests/fixtures/agent_memory_literature_pack.json \
  --auto-fallback --oop-domination-margin 0.05
```

### 5. 接入真实大模型与 openJiuwen SDK（环境变量注入 Key）
```powershell
$env:API_KEY = "sk-your-key"
$env:API_BASE_URL = "https://api.deepseek.com"
$env:MODEL_NAME = "deepseek-chat"
python -m research generate --study agent_memory `
  --literature-file tests/fixtures/agent_memory_literature_pack.json `
  --output-dir output/runs/agent_memory_live --enable-model --use-sdk --max-budget-usd 0.50
```
* 支持 `API_KEY` / `DEEPSEEK_API_KEY` / `OPENAI_API_KEY`，默认预算护栏 `--max-budget-usd 0.50`；
* `--use-sdk` 在检测到 `openjiuwen` 时自动经 `OpenJiuwenSDKGateway`（`ReActAgent + FrozenMessagesRail`）调用，未安装时诚实降级并写入 `fallback_reasons`；加 `--strict-live` 则严格非 0 退出；
* `--compile-pdf` 自动适配 Linux TeX Live 与 Windows MiKTeX（不再硬编码 `-disable-installer`）。

### 6. 运行自动化测试套件
```bash
python -m pytest -m "offline_core or e2e_offline" -q --tb=short
```

---

## 三、证据溯源与科学边界

| 证据类别 | 位置 | 说明与边界 |
|---|---|---|
| 现场端到端产物 | `output/runs/<run_id>/` | 一条 `generate` 命令生成完整论文、图件、证据账本与四层质检（`L1–L4`）；不入库，可随时重跑 |
| 历史冻结论文与评审 | `output/review_upgrade_20261106/paper/`、`output/paper/`、`docs/external_reviews/` | 保留历史记忆升级稿、初版基线稿与第三轮 Pilot 审计论文的 Stanford Agentic Reviewer **4.9 / 10** 盲审全文（私有 Token 已从公开仓库脱敏移除）；不代表 ICLR 录用或最终赛题总分 |
| 第三方质检技能包 | `research/skillpacks/open-research-skills/` | 固定提交只读调用，不修改第三方校验器源码 |

统一科学边界：摘要级文献阅读不证明全局新颖性；离线确定性基准不替代真实大规模在线模型评测；超出已注册执行器的主题返回 `implementation_required` 并输出 `method_program.json`，绝不编造实验结果。
