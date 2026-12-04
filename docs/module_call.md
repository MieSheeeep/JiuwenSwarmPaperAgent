# openJiuwen / JiuwenSwarm 模块调用说明（Module Call）

本文档说明本系统对华为 **openJiuwen** 核心 SDK 与 **JiuwenSwarm** 源码扩展模块的实际调用位置、接口契约及运行边界。

---

## 一、openJiuwen 核心 SDK 调用清单

| SDK 模块与符号 | 本项目调用位置 | 实际用途与契约 |
|---|---|---|
| `openjiuwen.core.single_agent.rail.base.AgentRail` | `upstream_jiuwen_rails/common/rails/{context_budget_rail,versioned_memory_rail,frozen_messages_rail}.py` | 三类自定义 Rail 的统一基类，通过 `before_invoke`、`before_model_call`、`after_model_call`、`on_model_exception` 接入智能体生命周期 |
| `openjiuwen.core.single_agent.agents.react_agent.ReActAgent`、`ReActAgentConfig`、`AgentCard` | `research/agent_invocation.py`、`baseline/runtime.py` | 为每次受控调用构造干净的 `ReActAgent` 实例并通过 `register_rail()` 挂载自研 Rail |
| `openjiuwen.core.foundation.llm.Model`、`ModelClientConfig`、`ModelRequestConfig` | `research/agent_invocation.py`、`research/model_gateway.py`、`baseline/runtime.py` | 统一封装模型客户端、超时、禁用自动重试（由外层账本显式控制），并按模型兼容性动态配置 `extra_body`（不再对 OpenAI / 标准 `deepseek-chat` 硬编码私有字段） |
| `openjiuwen.core.context_engine.base.ContextWindow` | `upstream_jiuwen_rails/common/rails/frozen_messages_rail.py` | 在 `FrozenMessagesRail` 中通过 `_FrozenContext` 保持预备消息的精确顺序，避免 SDK 重建窗口时改写消息 |
| `openjiuwen.core.foundation.llm.schema.message.{SystemMessage,UserMessage,AssistantMessage}` | `upstream_jiuwen_rails/common/rails/frozen_messages_rail.py` | 将标准角色字典转为 SDK 消息对象，供传输前一致性校验 |

---

## 二、JiuwenSwarm 源码扩展与原生 Skill 调用

| JiuwenSwarm 扩展组件 | 源码位置（Patch / 本地副本） | 调用方式与接入位置 |
|---|---|---|
| **`ContextBudgetRail` & `select_history`** | `jiuwenswarm/agents/harness/common/context_budget.py`<br>`jiuwenswarm/agents/harness/common/rails/context_budget_rail.py` | 在 `before_invoke` 中按预算与策略（`full` / `recent` / `retrieve` / `retrieve_summary`）筛选历史记录注入查询，并在 `after_model_call` 立即回调持久化响应与真实用量；由 `baseline/runtime.py` 调用 |
| **`VersionedMemoryRail` & `VersionedMemoryStore` & `select_records`** | `jiuwenswarm/agents/harness/common/versioned_memory.py`<br>`jiuwenswarm/agents/harness/common/rails/versioned_memory_rail.py` | 在结构化双时间存储（`valid_at`、`observed_at`、`set`/`delete`）上执行 7 种选择与消融策略并原子保留同最大生效时间的冲突组；由 `research/workflow/agent_memory_study.py`、`research/memory_run.py` 及 `tests/test_versioned_memory.py` 直接调用 |
| **`FrozenMessagesRail`** | `jiuwenswarm/agents/harness/common/rails/frozen_messages_rail.py` | 通过 `init()` 包装传输守卫并在 `before_model_call` / `after_model_call` 校验实际发送消息与预备消息逐字一致、禁止隐式工具调用与二次调用；已补齐至 `rails/__init__.py` 导出，由 `research/agent_invocation.py` 和 `research/paper_agent.py`（`--use-sdk` 模式下的 `OpenJiuwenSDKGateway`）调用 |
| **原生 Swarm Skill 与 Team 配置** | `skills/jiuwenswarm-paper-agent/SKILL.md`<br>`skills/jiuwenswarm-paper-agent/config/team_config.yaml` | 按 JiuwenSwarm `kind: swarm-skill` 与 `modes.team` 规范定义 Leader + 4 专职 Teammate 协作拓扑、工具白名单、预算护栏与三类 Rail 挂载声明 |

---

## 三、双目录布局兼容与环境探测

1. **双布局解析（`research/upstream_paths.py`）**：优先加载已应用补丁的 git submodule 路径 `upstream/jiuwenswarm/agents/harness/common/...`；若评测机未初始化 submodule，自动回退至仓库内的扁平同步副本 `upstream_jiuwen_rails/common/...`，保证离线测试与交付包解压后开箱即用。
2. **只读能力自检（`python -m research doctor`）**：检测 `python`、`openjiuwen` SDK 安装与版本、环境变量 API Key 与连通性、`pdflatex` 可用性，不产生任何 API 消耗。
3. **日志隔离修复**：已移除早期版本在模块导入时调用的全局 `logging.disable(logging.CRITICAL)`，改为仅在 `agent_invocation.py` 内局部调整 `openjiuwen` / `jiuwenswarm` logger 级别，避免静默宿主进程日志。
