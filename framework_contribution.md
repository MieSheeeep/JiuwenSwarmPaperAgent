# openJiuwen / JiuwenSwarm 框架贡献说明（Framework Contribution）

## 一、贡献定位与范围

本项目基于 **openJiuwen** `AgentRail` 扩展机制与 **JiuwenSwarm** Harness 架构（基准源码提交：`f0a69728c96b5961d993449f1a901cbd2f4dac5b`），开发并验证了 **3 项可复用 Harness Rail 组件 + 1 套原生 JiuwenSwarm 科研 Team Skill + 完整离线契约测试套件**，以源码、文档、统一补丁（`output/framework_contribution.patch`）及本地扁平副本（`upstream_jiuwen_rails/`）形式一并交付。

> **状态声明**：目前尚未向 `openJiuwen/jiuwenswarm` 上游仓库正式提交合并 PR（下方第五节已附好可直接提交的 PR 模板与核验命令）。我们如实说明本地适配边界，不宣称已被上游合并。

---

## 二、JiuwenSwarm 源码扩展清单（8 个补丁文件）

补丁位置：`output/framework_contribution.patch`（`git apply --stat` 验证通过，共 8 文件 / +528 行）；离线镜像位置：`upstream_jiuwen_rails/common/`。

| 组件 / 文件 | 新增 / 修改内容 | 解决的核心痛点与边界 |
|---|---|---|
| **`context_budget.py` & `rails/context_budget_rail.py`** | 新增按预算选择历史记录模块与 `ContextBudgetRail` | 在 `before_invoke` 按 `full / recent / retrieve / retrieve_summary` 注入预算内证据，并在 `after_model_call` 立即落盘响应与真实用量。约束对象为当前注入的历史证据，不改动持久化会话历史。 |
| **`versioned_memory.py` & `rails/versioned_memory_rail.py`** | 新增双时间结构化记忆存储 `VersionedMemoryStore`、7 策略选择器 `select_records` 与 `VersionedMemoryRail` | 引入 `valid_at` / `observed_at` 双截止过滤、删除墓碑（tombstone）保留与同最大 `valid_at` 原子冲突组打包，避免迟到旧事实覆盖新事实或截断擦除冲突。仅面向结构化记录，不含自由文本抽取或分布式并发事务。 |
| **`rails/frozen_messages_rail.py`** | 新增精确消息传输与单次调用护栏 `FrozenMessagesRail` | 在传输前通过 `_CheckedModel` 与 `_FrozenContext` 校验实际发往模型的消息与预备消息逐字一致，禁止未授权工具与二次调用，响应返回立即触发同步回调保存可计费证据。已移除早期全局 `logging.disable(logging.CRITICAL)` 副作用。 |
| **`rails/__init__.py`** | 导出 `ContextBudgetRail`、`FrozenMessagesRail`、`VersionedMemoryRail` | 修复此前遗漏 `FrozenMessagesRail` 导出的问题，三类 Rail 均可通过标准 `jiuwenswarm.agents.harness.common.rails` 导入。 |
| **`docs/frozen_messages_rail.md` & `docs/versioned_memory.md`** | 补充两份独立组件设计文档与使用示例 | 明确接口参数、策略语义、版本约束与离线测试命令。 |

---

## 三、JiuwenSwarm 原生科研 Skill 贡献

* **`skills/jiuwenswarm-paper-agent/SKILL.md`**：符合 `kind: swarm-skill` 规范的多智能体科研论文生成技能定义，编排 Leader（`research_orchestrator`）与 4 类专职 Teammate（文献、实验、写作、冷审），显式声明三类 Rail 挂载与预算/质检约束。
* **`skills/jiuwenswarm-paper-agent/config/team_config.yaml`**：面向 JiuwenSwarm `modes.team` 的团队配置模板（仅引用环境变量 `${API_KEY}`，不含明文密钥）。

---

## 四、可复现验证命令

### 1. 校验补丁语法与上游应用
```bash
git apply --stat output/framework_contribution.patch
python scripts/prepare_upstream.py
```

### 2. 运行离线框架与系统测试套件（零费用、零网络）
```bash
python -m pytest -m "offline_core or e2e_offline" -q --tb=short
python -m unittest discover -s tests -p "test_versioned_memory.py" -v
python -m unittest discover -s tests -p "test_baseline.py" -v
```

---

## 五、上游 PR 提交指南与开源清单（待团队队长用个人账号操作）

> 赛题要求提供上游 PR 链接，且获奖队伍需将作品开源至 AtomGit `https://gitcode.com/openJiuwen/agent-store`。

1. **向 `openJiuwen/jiuwenswarm` 提交 PR**：
   * Fork `https://atomgit.com/openJiuwen/jiuwenswarm`（或 GitHub 镜像 `openJiuwen-ai/jiuwenswarm`）；
   * 切出新分支：`git checkout -b feat/research-harness-rails`；
   * 应用本仓干净补丁：`git apply /path/to/JiuwenSwarmPaperAgent/output/framework_contribution.patch`；
   * 附上对应单测 `tests/test_versioned_memory.py`、`tests/test_baseline.py`、`tests/test_agent_invocation.py`；
   * PR 标题建议：`feat(harness): add opt-in ContextBudgetRail, VersionedMemoryRail, and FrozenMessagesRail for auditable research agents`；
   * 提交后将 PR URL 填入下方：
     * **上游 PR 链接**：`[待队长提交后填写实际 PR URL]`
     * **AtomGit 开源仓库链接**：`[待开源至 https://gitcode.com/openJiuwen/agent-store 后填写]`
