---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# ZeekAgent 功能设计蓝图

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

> **版本**：V1.0  
> **日期**：2026-09-04  
> **技术基础**：LangGraph + LangChain  
> **存储**：SQLite（`zeek.db`）

---

## 目录

1. [核心架构](#1-核心架构)
2. [两种使用模式](#2-两种使用模式)
3. [Agent 体系](#3-agent-体系)
4. [Provider 系统](#4-provider-系统)
5. [会话管理](#5-会话管理)
6. [持久化记忆](#6-持久化记忆)
7. [上下文压缩与可视化](#7-上下文压缩与可视化)
8. [Skill 系统](#8-skill-系统)
9. [MCP 管理](#9-mcp-管理)
10. [Plugin 系统](#10-plugin-系统)
11. [安全模型](#11-安全模型)
12. [工具系统](#12-工具系统)
13. [命令系统](#13-命令系统)
14. [扩展机制](#14-扩展机制)
15. [存储架构](#15-存储架构)
16. [错误处理与恢复](#16-错误处理与恢复)

---

## 1. 核心架构

### 1.1 总体设计原则

- **引擎即本地服务**：Python + LangGraph 引擎不直接面向用户，而是打包为本地后台服务（FastAPI 构建）；前端/客户端通过 HTTP/SSE 与服务通信，引擎与 UI 完全解耦
- **同一引擎，两种 UI**：对话模式和工作流模式共享底层 LangGraph 引擎
- **对话模式是隐式图**：对话模式底层是一个固定结构的 LangGraph 图，运行时根据 Agent 模式动态调整节点行为
- **工作流模式是显式图**：用户自由编排节点和边，充分释放 LangGraph 图的能力
- **一切皆可配置**：Agent、工具、Skill、模型、权限——所有行为都由配置驱动

### 1.2 技术栈

| 层次 | 技术 |
|------|------|
| Agent 引擎 | LangGraph + LangChain |
| 模型抽象 | LangChain `BaseChatModel` |
| 事件流 | LangChain `stream_events(version="v3")` |
| 短期记忆 / 压缩 | Checkpoint（`SqliteSaver`）+ `SummarizationMiddleware` |
| 长期记忆 | LangGraph `SqliteStore`（B 层，embedding 可选） |
| 本地服务 | Python + FastAPI（HTTP REST + SSE） |
| 存储 | SQLite（单文件 `zeek.db`） |
| 前端 | 客户端形态待定（TUI / Electron / Web），通过 HTTP/SSE 与本地服务通信 |

### 1.3 客户端-服务架构

ZeekAgent 采用**本地服务 + 可替换客户端**的分离架构。Python + LangGraph 引擎是最终 Agent 应用的**本地服务层**——它以本地后台进程的形式运行（FastAPI 构建），不包含任何用户界面。所有用户可见的部分（终端 UI、桌面应用、Web 界面、未来的 IDE 插件）都是这个服务的客户端，通过统一协议与服务通信和互操作。

```mermaid
graph TB
    subgraph Clients["客户端层（可替换）"]
        TUI["TUI 终端客户端"]
        Electron["Electron 桌面客户端"]
        Web["Web 客户端"]
        IDE["IDE 插件（未来）"]
    end

    subgraph Server["本地服务层（Python + FastAPI）"]
        REST["REST API<br/>发送消息 / 审批 / 配置管理 / 会话操作"]
        SSE["SSE 端点<br/>流式事件推送"]
        Engine["LangGraph 引擎<br/>对话模式 + 工作流模式"]
        DB[("zeek.db")]
    end

    Clients -->|"HTTP 请求（指令）"| REST
    SSE -->|"SSE 事件流（实时推送）"| Clients
    REST --> Engine
    Engine --> SSE
    Engine --> DB
```

#### 通信协议分工

| 通信方式 | 方向 | 用途 |
|----------|------|------|
| **HTTP REST**（请求-响应） | 客户端 → 服务 | 发送消息、批准/拒绝高危操作、切换 Agent 模式、会话管理（创建/分叉/恢复/导出）、配置 CRUD（Agent / Skill / MCP / Provider）、工作流编辑与调试控制 |
| **SSE**（服务端推送） | 服务 → 客户端 | 流式正文/思维链/工具调用、阶段进度、子 Agent 状态、token 统计、权限确认请求、MCP 连接状态变更 |

#### 事件流映射

LangChain `stream_events(version="v3")` 的投影直接映射为 SSE 事件类型，客户端按事件类型分别渲染：

| LangChain 投影 | SSE 事件类型 | 客户端渲染 |
|---------------|-------------|-----------|
| `message.text` | `message.delta` | 正文流式渲染 |
| `message.reasoning` | `reasoning.delta` | 思维链折叠区 |
| `message.tool_calls` | `tool_call.delta` | 工具调用卡片（参数流式） |
| `stream.tool_calls` | `tool.execution` | 工具执行状态（输入/输出增量/错误） |
| `stream.subgraphs` | `subagent.event` | 子 Agent 卡片（可展开） |
| State 快照（自定义） | `phase.change` | 阶段进度指示器 |
| 权限检查（自定义） | `approval.request` | 高危操作确认弹窗 |
| usage metadata（自定义） | `token.usage` | Token 统计面板 |

#### 为什么是 SSE 而非 WebSocket

Agent 场景的通信模式天然不对称：客户端指令是**低频请求-响应**（发一条消息、点一次批准），服务端事件是**高频单向推送**（token 级流式输出）。SSE 的单向推送正好匹配这一模式，且：

- 基于 HTTP，自动重连（`Last-Event-ID`），穿透代理，无需协议升级
- 与 OpenAI / Anthropic API 的流式模式一致，前端生态成熟（`EventSource` / fetch stream）
- 客户端到服务的反向操作（审批、打断）用普通 HTTP POST 即可，不需要双向长连接

#### 架构收益：前端可替换

REST API + SSE 事件类型定义是唯一的契约。任何实现该契约的客户端都能驱动完整的 ZeekAgent 功能——TUI、Electron、Web、IDE 插件均无特权。服务端也因此可以独立测试：`curl` 请求 REST 接口、订阅 SSE 端点，即可触发并观察一次完整的对话流。

---

## 2. 两种使用模式

### 2.1 对话模式（Coding Agent）

在特定工作目录打开，与 Agent 对话，Agent 执行任务。底层是一个**隐式 LangGraph 图**，采用阶段化设计，模拟专业开发者的工作流程。

#### 2.1.1 隐式图总览

```mermaid
graph TD
    UserInput(["👤 UserInput"]) --> ctx

    subgraph P0["Phase 0: Context Prepare"]
        ctx["📋 CONTEXT PREPARE<br/>注入记忆 / Skill 索引<br/>项目结构 / 环境信息"]
    end

    ctx --> intent

    subgraph P1["Phase 1: Intent Analyze"]
        intent["🧠 INTENT ANALYZE<br/>主 Agent 轻量 LLM 调用<br/>输出结构化意图分类"]
    end

    intent --> route{"🔀 策略路由<br/>Phase 2"}

    route -->|"question / research"| quick["💬 QUICK ANSWER<br/>主 Agent 直接回答<br/>(可调用 researcher)"]
    route -->|"code_change(simple)<br/>debug"| exec_direct["⚡ EXECUTE DIRECT<br/>跳过规划，直接进入执行"]
    route -->|"code_change(complex)<br/>plan"| plan_first["📐 PLAN FIRST<br/>主 Agent + architect<br/>+ researcher"]

    plan_first --> exec

    subgraph P3["Phase 3: Execute"]
        exec["🔧 EXECUTE<br/>主 Agent 完整循环<br/>读取 → 修改 → 工具调用<br/>← → 子 Agent 并行委托"]
        sub_agents["🤖 子 Agent 并行池<br/>code-reviewer / architect<br/>tester / researcher / devops"]
    end

    exec_direct --> exec
    exec <--> sub_agents

    exec --> verify_check{"验证条件<br/>needs_verification?<br/>有文件变更?"}

    quick --> response

    verify_check -->|"否"| response

    subgraph P4["Phase 4: Verify"]
        verify_check -->|"是"| verify["✅ VERIFY 并行执行"]
        verify --> tester["🧪 tester"]
        verify --> reviewer["🔍 reviewer"]
        verify --> linter["📏 linter (shell)"]
        tester --> merge["汇总验证结果"]
        reviewer --> merge
        linter --> merge
        merge --> pass{"全部通过?"}
        pass -->|"否<br/>(最多 3 次)"| fix["🩹 FIX<br/>主 Agent 自动修复"]
        fix --> exec
    end

    pass -->|"是"| response

    subgraph P5["Phase 5: Response"]
        response["📊 RESPONSE<br/>汇总结果<br/>diff 摘要 / 变更清单<br/>子 Agent 报告 / token 统计"]
    end

    response --> UserOutput(["👤 输出给用户"])

    style UserInput fill:#4a9eff,color:#fff
    style UserOutput fill:#4a9eff,color:#fff
    style ctx fill:#6366f1,color:#fff
    style intent fill:#8b5cf6,color:#fff
    style route fill:#a78bfa,color:#fff
    style quick fill:#10b981,color:#fff
    style exec_direct fill:#f59e0b,color:#fff
    style plan_first fill:#f59e0b,color:#fff
    style exec fill:#ef4444,color:#fff
    style sub_agents fill:#f97316,color:#fff
    style verify fill:#06b6d4,color:#fff
    style tester fill:#14b8a6,color:#fff
    style reviewer fill:#14b8a6,color:#fff
    style linter fill:#14b8a6,color:#fff
    style merge fill:#06b6d4,color:#fff
    style fix fill:#f43f5e,color:#fff
    style response fill:#8b5cf6,color:#fff
    style pass fill:#a78bfa,color:#fff
    style verify_check fill:#a78bfa,color:#fff
```

#### 2.1.2 各阶段详解

**Phase 0 — CONTEXT PREPARE（上下文准备）**

非 LLM 节点，在 Agent 开始推理前自动执行：

| 步骤 | 说明 |
|------|------|
| 注入项目结构 | 读取 `.zeek/` 配置、项目目录树摘要 |
| 注入持久化记忆 | RAG 检索 Top-K 条 B 层记忆，注入 State |
| 加载活跃 Skill | 将 Skill 索引列表注入 State（后续按需加载完整内容） |
| 收集环境信息 | OS、Shell、Git 分支、最近变更文件列表 |
| 注入 Agent 列表 | 将可用子 Agent 的名称和一句话描述注入 State |

**Phase 1 — INTENT ANALYZE（意图分析）**

主 Agent 执行一次轻量 LLM 调用（低 token 消耗），输出结构化分类结果：

```json
{
  "intent": "code_change | question | debug | plan | research",
  "complexity": "simple | moderate | complex",
  "estimated_files": 3,
  "needs_plan": false,
  "needs_verification": true,
  "suggested_sub_agents": ["tester"]
}
```

**Phase 2 — 策略路由**

根据意图分类，路由到不同子流程：

| 意图 | 路由 | 说明 |
|------|------|------|
| `question` | → QUICK ANSWER | 纯问答，直接回答，不经过执行和验证阶段 |
| `research` | → QUICK ANSWER | 调研类，调用 researcher 子 Agent 后直接回答 |
| `plan` | → PLAN FIRST | 先规划后执行，调用 architect + researcher |
| `code_change` (simple) | → EXECUTE DIRECT | 简单修改，直接执行 |
| `code_change` (moderate/complex) | → PLAN FIRST | 先规划后执行 |
| `debug` | → EXECUTE DIRECT | 调试类，直接进入执行阶段进行诊断 |

**Phase 3 — EXECUTE（执行阶段）**

核心阶段，主 Agent 在这一阶段进行完整的 LLM + Tool Calling 循环。这是图中最"重"的节点，包含：

- 读取相关文件
- 搜索代码库
- 调用 `edit_file` / `write_file` 修改代码
- 调用 `run_shell` 执行命令
- 通过 `delegate_task` 并行委托子 Agent
- 通过 `use_skill` 按需加载 Skill

执行阶段支持**子 Agent 并行调用**：主 Agent 可在同一轮中同时派发任务给多个子 Agent，LangGraph 通过 `Send` API 并行执行，等待所有子 Agent 完成后整合结果。

**Phase 4 — VERIFY（验证阶段）**

条件触发：仅当意图分析标记 `needs_verification: true` 或执行阶段产生了文件变更时进入。

验证阶段的核心是**并行执行**：

```mermaid
graph TD
    exec["🔧 来自 EXECUTE"] --> verify["✅ VERIFY<br/>并行派发"]

    verify --> tester
    verify --> reviewer
    verify --> linter

    subgraph parallel["⚡ 并行执行"]
        tester["🧪 tester<br/>编写并运行测试"]
        reviewer["🔍 reviewer<br/>代码审查 + 安全审计"]
        linter["📏 linter<br/>shell 执行 lint 工具"]
    end

    tester --> merge["汇总验证结果"]
    reviewer --> merge
    linter --> merge

    merge --> pass{"全部通过?"}

    pass -->|"✓ 通过"| response["📊 RESPONSE"]
    pass -->|"✗ 未通过<br/>(第 1-3 次)"| fix["🩹 FIX<br/>主 Agent 自动修复"]
    pass -->|"✗ 第 4 次"| halt["⛔ 暂停<br/>报告用户，等待决策"]

    fix --> exec

    style exec fill:#ef4444,color:#fff
    style verify fill:#06b6d4,color:#fff
    style tester fill:#14b8a6,color:#fff
    style reviewer fill:#14b8a6,color:#fff
    style linter fill:#14b8a6,color:#fff
    style merge fill:#06b6d4,color:#fff
    style fix fill:#f43f5e,color:#fff
    style halt fill:#dc2626,color:#fff
    style response fill:#8b5cf6,color:#fff
    style pass fill:#a78bfa,color:#fff
```

**FIX 循环规则**：
- 最多自动修复 **3 次**，超过后暂停并报告用户
- 每次修复后重新进入 EXECUTE 阶段，修改后再次 VERIFY
- 修复范围仅限于前一阶段修改的文件，防止扩散

**Phase 5 — RESPONSE（响应汇总）**

最终节点，汇总整个会话的产物：

| 输出项 | 说明 |
|--------|------|
| 正文回复 | 任务完成摘要、关键决策说明 |
| 变更清单 | 修改了哪些文件、增删行数 |
| Diff 预览 | 每个文件的变更 diff（可折叠） |
| 子 Agent 报告 | 各子 Agent 的执行摘要（可展开） |
| Token 统计 | 各阶段 token 消耗明细 |
| 建议操作 | 如"建议运行 `npm test` 验证"、"建议提交代码" |

#### 2.1.3 阶段可见性

用户可在对话界面中看到当前所处的阶段，以进度指示器形式展示：

```
[Context] → [Intent] → [Plan] → [Execute ●] → [Verify] → [Done]
```

- 已完成阶段显示为绿色 ✓
- 当前阶段显示为旋转动画 ●
- 跳过阶段显示为灰色 —
- 失败阶段显示为红色 ✗

这使用户随时了解 Agent 在做什么，而非面对一个黑盒。

#### 2.1.4 多 Agent @ 提及

用户在对话中可以通过 `@agent-name` 语法直接指定调用某个子 Agent，无需等待主 Agent 自主决策。这是一种主动引导机制——用户明确知道需要哪个子 Agent 的能力，跳过主 Agent 的自主判断环节。

**语法**：

```
@code-reviewer 审查一下 auth.py
@tester @code-reviewer 帮我测试和审查
```

**解析流程**：在 Phase 1 Intent Analyze 之前，消息预处理器扫描用户输入，提取所有 `@agent-name` 指令，将指定的子 Agent 强制加入 `suggested_sub_agents` 列表。例如用户输入 `@tester 给 auth.py 写测试`，预处理器提取出 `suggested_sub_agents = ["tester"]`，后续意图分析发现 `suggested_sub_agents` 已有值则不再覆盖。

**覆盖行为**：用户 `@` 指定后，主 Agent 仍然会执行意图分析，但 `suggested_sub_agents` 被用户指定覆盖。主 Agent 不能跳过这些子 Agent——它们从"建议"变成了"必须"。例如用户 `@tester`，主 Agent **必须**调用 tester，但还可以在此基础上自主调用额外的子 Agent（如 `code-reviewer`）。

**自动补全**：输入 `@` 时弹出子 Agent 列表自动补全，显示名称和一句话描述。补全面板支持模糊搜索，输入 `@test` 即可匹配 `tester`。

**与自主调用的关系**：

| 场景 | 主 Agent 行为 |
|------|-------------|
| 用户没有 `@` 任何子 Agent | 主 Agent 自主决定是否调用、调用哪个子 Agent |
| 用户 `@tester` | 主 Agent 必须调用 tester，还可以自主调用其他子 Agent |
| 用户 `@tester @code-reviewer` | 主 Agent 必须调用 tester 和 code-reviewer，还可以自主调用其他 |
| 用户 `@` 指定了不存在的子 Agent | 提示用户"子 Agent xxx 不存在"，列出可用子 Agent |

#### 2.1.5 对话模式的其他特性

- 支持实时流式输出，通过 LangChain 事件流投影区分思维链、正文、工具调用
- 支持查看改动文件（diff 视图）、一键接受/拒绝变更
- 对话可以随时"提升"为工作流模板
- 执行阶段支持用户实时干预（`Enter` 发送新指令打断当前执行）

### 2.2 工作流模式（Agent 工作流编排）

- 用户自由编排 Agent 工作流，发挥 LangGraph 图的能力
- 编辑方式：**拖拽画布 + 声明式配置（YAML）**，两者可互转
- 节点类型：
  - **LLM Agent 节点**：System Prompt + 工具集 + 模型配置
  - **代码节点**：Python/JS 沙箱执行
  - **条件分支节点**：基于 State 的路由
  - **人工审批节点**：暂停等待用户输入
  - **MCP 工具节点**：直接调用单个 MCP 工具
  - **子图节点**：嵌套另一个工作流
- 实时调试：单步执行、断点、State 检查器
- 工作流可嵌入对话：主 Agent 通过 `run_workflow` 工具调用

### 2.3 两种模式的互转

- 对话 → 工作流：AI 分析对话历史，识别步骤边界，自动生成工作流图，用户确认并调整后保存
- 工作流 → 对话：对话中通过 `run_workflow` 工具调用预定义工作流，结果返回对话

---

## 3. Agent 体系

### 3.1 主 Agent

主 Agent 是可扩展的——Build / Plan / Sim 只是内置的三种预定义主 Agent，用户可以自定义主 Agent。

#### 内置主 Agent

| 主 Agent | 权限 | 工具 | 子 Agent 调用 | 说明 |
|----------|------|------|:---:|------|
| **Build** | 工作区完全权限 | 完整工具集 + MCP | 全部子 Agent | 执行模式，直接编写和修改代码 |
| **Plan** | 工作区只读* | 只读工具集（无 MCP） | 仅只读子 Agent | 规划模式，分析需求并输出计划文档 |
| **Sim** | 待定 | 待定 | 待定 | 极简模式，参考 Pi 哲学——最少 token 完成任务。V2 实现 |

> *Plan Agent 使用 `workspace_readonly` 权限，但 `write_file` 工具额外绑定 `.plan/` 目录白名单，使其可以在该目录下写入计划文档。这是工具级别的路径限制，而非独立的权限层级。

- **模式切换**：消息级别，用户通过 `/plan`、`/build` 命令或点击模式切换按钮
- **Plan → Build 过渡**：同一会话内自然延续，Plan 模式产出的计划文档作为上下文，Build 模式直接读取执行

#### 用户自定义主 Agent

用户可以在 `.zeek/agents/` 下创建自定义主 Agent，在会话顶部切换。

### 3.2 内置子 Agent（5 个）

| 子 Agent | 职责 | 可用工具 |
|----------|------|---------|
| **code-reviewer** | 代码审查 + 调试：审查代码质量、安全性、性能；分析错误日志和 stack trace | 只读工具（read_file, search_files, search_content, git_status, git_diff, web_search, web_fetch）+ use_skill |
| **architect** | 架构设计：需求分析、技术选型、数据库 Schema 设计、API 设计 | 只读工具（read_file, search_files, search_content, list_directory, web_search, web_fetch）+ use_skill |
| **tester** | 测试：编写测试代码、运行测试、分析失败原因 | 读工具 + write_file + run_shell + use_skill |
| **researcher** | 调研：搜索技术文档、API 用法、最佳实践、开源方案对比 | web_search + web_fetch + use_skill |
| **devops** | DevOps + 文档：Shell 脚本、Docker/CI 配置、README、API 文档 | 读工具 + write_file + edit_file + run_shell + use_skill |

### 3.3 子 Agent 调用机制

- 主 Agent 通过 `delegate_task` 工具调用子 Agent
- 子 Agent 拥有**独立上下文窗口**，只接收任务描述和必要上下文
- 子 Agent 执行完成后返回结果摘要
- **并行调用**：主 Agent 可同时派发任务给多个子 Agent（通过 LangGraph `Send` API）
- **并发上限**：默认 5 个，用户可配置
- **递归限制**：V1 只支持一层委托（主 Agent → 子 Agent），子 Agent 不可调用其他子 Agent
- **模型跟随**：子 Agent 默认跟随主 Agent 的模型，用户可单独配置

### 3.4 Agent 定义格式

Agent 定义分为两类：**内置 Agent** 和 **用户自定义 Agent**，存储方式不同。

#### 内置 Agent（Python 代码）

内置 Agent 随应用安装包分发，使用 Python `@dataclass` 定义在 `zeekagent/builtin/agents.py` 中，不暴露为文件：

```python
from dataclasses import dataclass
from typing import Literal

@dataclass
class AgentConfig:
    name: str
    type: Literal["main", "sub"]
    description: str
    system_prompt: str
    model: str | None = None          # None = 跟随主模型
    tools: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    sub_agents: list[str] = field(default_factory=list)  # 仅 main 有效
    permission: Literal["workspace_readonly", "workspace_full", "full"] = "workspace_full"

# 内置 Agent 注册表
BUILTIN_AGENTS: dict[str, AgentConfig] = {
    "build": AgentConfig(
        name="build",
        type="main",
        description="默认的编码执行 Agent，拥有完整的工具集和子 Agent 调用权限",
        system_prompt="你是一个专业的软件开发助手...",
        tools=["read_file", "write_file", "edit_file", "run_shell", ...],
        sub_agents=["code-reviewer", "architect", "tester", "researcher", "devops"],
        permission="workspace_full",
    ),
    "plan": AgentConfig(...),
    "code-reviewer": AgentConfig(...),
    # ... 其余内置 Agent
}
```

**优势**：零 I/O 启动开销、编译期类型安全、不暴露文件给用户、随代码版本管理。

#### 用户自定义 Agent（YAML 文件）

用户自定义 Agent 以 YAML 文件存储在 `.zeek/agents/` 或 `~/.zeek/agents/` 目录下。自定义 Agent 分两种模式：

**模式一：完全自定义（全新 Agent）**

```yaml
# .zeek/agents/my-agent.yaml
name: my-code-agent
type: main
description: 我的自定义编码助手，专注于 Python 后端开发
system_prompt: |
  你是一个专业的 Python 后端开发者...
model: null
tools:
  - read_file
  - write_file
  - edit_file
  - run_shell
skills:
  - python-best-practices
sub_agents:
  - code-reviewer
  - tester
permission: workspace_full
```

**模式二：覆盖内置 Agent（补丁模式）**

```yaml
# .zeek/agents/code-reviewer.yaml
name: code-reviewer
type: sub
extends: builtin    # 继承内置 code-reviewer 的全部字段
skills:
  - security-audit  # 额外添加 Skill
tools:
  - read_file
  - search_files
  - search_content
  - web_search
  - web_fetch
  - use_skill
  - run_shell      # 新增：允许执行 shell（如运行 linter）
```

当 `extends: builtin` 时，YAML 中显式声明的字段会覆盖内置 Agent 的对应字段，未声明的字段保持内置值。`tools` 字段的行为是**完全替换**而非追加——如果覆盖了 `tools`，必须列出所有需要的工具，包括原本内置就有的。

#### AgentRegistry：统一的加载与查找

```python
class AgentRegistry:
    """统一的 Agent 注册表，合并内置和用户自定义 Agent。"""

    def __init__(self, project_root: str):
        self.builtin = BUILTIN_AGENTS
        self.project_dir = Path(project_root) / ".zeek" / "agents"
        self.global_dir = Path.home() / ".zeek" / "agents"

    def get(self, name: str) -> AgentConfig:
        """查找 Agent，优先级：项目级 > 用户全局级 > 内置"""
        for loader in [self._load_from_project, self._load_from_global]:
            config = loader(name)
            if config:
                return config
        if name in self.builtin:
            return self.builtin[name]
        raise ValueError(f"Agent '{name}' 不存在")

    def list_all(self) -> list[AgentConfig]:
        """列出所有可用 Agent，用户定义覆盖同名内置"""
        agents = dict(self.builtin)
        for yaml_file in self._find_all_yaml_files():
            config = self._parse_yaml(yaml_file)
            if config.extends == "builtin" and config.name in self.builtin:
                # 补丁模式：合并内置 + 用户覆盖
                config = self._merge(self.builtin[config.name], config)
            agents[config.name] = config
        return list(agents.values())
```

**加载优先级**：`.zeek/agents/`（项目级）> `~/.zeek/agents/`（用户全局级）> 内置代码。同名 Agent 高优先级覆盖低优先级。

### 3.5 AGENTS.md 支持

ZeekAgent 遵循 Agent Skills 生态的 `AGENTS.md` 约定，支持用户在项目根目录和用户目录下放置 Agent 指令文件。`AGENTS.md` 的内容会在 **Phase 0: Context Prepare** 阶段注入主 Agent 的 System Prompt，作为全局指令。

#### 文件位置与优先级

| 级别 | 路径 | 优先级 | 说明 |
|------|------|:---:|------|
| 用户级 | `~/.zeek/AGENTS.md` | 低 | 跨项目通用的个人偏好和指令 |
| 项目级 | `<项目根目录>/AGENTS.md` | 高 | 项目特定的编码规范、架构决策、团队约定 |

项目级会追加在用户级之后，两者内容不覆盖。如果项目级需要覆盖用户级的某条规则，在项目级 AGENTS.md 中明确声明覆盖。

#### 示例

**用户级 `~/.zeek/AGENTS.md`**：
```markdown
# 个人偏好

- 我偏好使用 pnpm 而非 npm
- 代码注释使用中文
- 提交信息使用英文，遵循 Conventional Commits 规范
- 不要自动提交代码，等我确认后再提交
```

**项目级 `AGENTS.md`**（放在项目根目录）：
```markdown
# 项目指令

## 技术栈
- 后端：Python 3.11+，FastAPI，SQLAlchemy 2.0
- 前端：TypeScript，React 18，Vite
- 数据库：PostgreSQL 16

## 编码规范
- 所有 Python 函数必须有类型注解
- 使用 ruff 格式化代码，配置文件在 pyproject.toml
- 测试覆盖率不低于 80%

## 架构决策
- 使用 Repository 模式封装数据访问层
- API 版本通过 URL 前缀管理（/api/v1/）
- 所有 API 端点需要认证中间件
```

#### 与 System Prompt 的关系

AGENTS.md 的内容在 Phase 0 中注入，位于 System Prompt 的末尾（在 Skill 索引和记忆注入之后）：

```
[System Prompt 主体]
  ↓
[AGENTS.md 用户级内容]
  ↓
[AGENTS.md 项目级内容]
  ↓
[Skill 索引列表]
  ↓
[持久化记忆 RAG 注入]
  ↓
[用户消息]
```

这样 Skill 和记忆可以覆盖 AGENTS.md 中的通用规则，Skill 的优先级最高。

#### 与其他工具的兼容性

`AGENTS.md` 是 Claude Code、ZCode、Cursor、GitHub Copilot 等工具的通用约定。ZeekAgent 的 `~/.zeek/AGENTS.md` 和项目根目录 `AGENTS.md` 与这些工具完全兼容——同一份文件可以在多个工具中共用。同时 ZeekAgent 也支持从 `~/.agents/AGENTS.md` 和 `.agent/AGENTS.md` 读取（兼容旧路径，优先级最低）。

---

## 4. Provider 系统

### 4.1 内置 Provider 支持

LangChain 已原生支持 70+ Provider，包括：
- OpenAI、Anthropic、Google Gemini、DeepSeek、Groq、Mistral、Ollama 等
- 通过 `ChatOpenAI(base_url=...)` 支持任何 OpenAI 兼容端点

本应用直接使用 LangChain 的 `BaseChatModel` 体系，无需额外实现。

### 4.2 自定义 Provider

用户可以自行配置自定义 Provider，支持三种协议：

| 协议 | 说明 | 对应 LangChain 类 |
|------|------|------------------|
| OpenAI Chat | `/v1/chat/completions` | `ChatOpenAI` |
| OpenAI Response | `/v1/responses` | `ChatOpenAI(use_responses_api=True)` |
| Anthropic Message | Anthropic Messages API | `ChatAnthropic` |

**配置项**：
- Provider 名称
- 协议类型（OpenAI Chat / OpenAI Response / Anthropic Message）
- Base URL
- API Key（或环境变量引用如 `$OPENAI_API_KEY`）
- 模型列表（自动探测 `/v1/models` 或手动输入）
- 模型能力声明（最大上下文、Vision、Tool Calling、Structured Output 支持）
- **Embedding 模型（可选）**：为 B 层记忆的语义检索提供向量化能力，支持任意 OpenAI 兼容 embedding 端点；未配置时记忆检索退化为关键词过滤

**自动探测**：填写 Base URL 后自动探测 `/v1/models` 获取模型列表，探测失败时允许手动输入。

**连接测试**：用协议对应的最小请求验证，失败时给出明确错误信息。

### 4.3 配置层级

- **用户级**：所有项目共享的 Provider 配置
- **项目级**：`.zeek/config.yaml` 中的 Provider 配置，覆盖用户级

### 4.4 API Key 管理

- 本地加密存储
- 支持环境变量引用（`$OPENAI_API_KEY`）
- 支持不同项目使用不同 API Key

### 4.5 模型切换

- 对话中随时切换模型（`/model` 命令或 `Ctrl+L`）
- 上下文自动转换为目标模型的消息格式
- 不兼容的内容在转换时丢弃并提示用户

---

## 5. 会话管理

### 5.1 会话结构

- **工作区 → 会话**（隐式项目）：多个会话共享一个工作目录
- 打开应用时选择一个目录，该目录下的所有会话自动共享项目级配置
- 支持"无工作目录"模式（纯聊天，无文件操作）
- UI 布局：左侧会话列表，中间对话框（类似 Codex）

### 5.2 会话树（分叉）

- 会话以**树形结构**存储，支持分叉（V1 必需）
- 分叉触发：右键消息 → "从这里分叉"
- 分叉继承：
  - 分叉点前的全部对话历史
  - 分叉点前的文件变更记录（自动 apply）
- 分叉出的新会话继承原会话的会话级批准
- UI 呈现为可折叠的树状结构

### 5.3 会话恢复

- 全量对话记录持久化存储
- 恢复时通过上下文压缩模块重建上下文窗口
- 支持从任意 checkpoint 恢复

### 5.4 会话导出

- 导出为 HTML / Markdown / JSON
- 分享为 GitHub Gist

---

## 6. 持久化记忆

### 6.1 记忆层级

| 层级 | 内容 | 存储 |
|------|------|------|
| **A 层** | 全量对话记录（原始消息） | `messages` 表 |
| **B 层** | 结构化知识（用户偏好、项目结构、技术决策、约束条件） | LangGraph `SqliteStore` |
| **C 层** | 项目级知识图谱 | V2 保留 |

V1 实现 A 层和 B 层。

**分层依据**：

- **A 层**服务于应用层查询（会话列表、树形渲染、分叉、全文搜索）。LangGraph checkpoint 虽然持久化了完整 State（含消息），但那是图恢复格式，不适合应用层查询——两者有意分工
- **B 层**直接采用 LangGraph 的长期记忆原语 **Store**，不再手写记忆表和 RAG 检索管线

### 6.2 B 层存储：LangGraph Store

B 层使用 LangGraph 的跨线程长期记忆 **Store**（`SqliteStore`，与 `zeek.db` 同库，表由 Store 自动创建管理）。Store 以 JSON 文档组织记忆，通过 namespace（类似目录）+ key（类似文件名）定位。

**命名空间设计**（对应三级作用域）：

| 作用域 | namespace |
|--------|-----------|
| 项目级 | `("projects", project_id, "memories")` |
| 用户级 | `("users", user_id, "memories")` |

**读写 API**：

```python
# 写入（提取 Agent 产出后 / 用户明确要求记住时）
store.put(
    ("projects", project_id, "memories"),
    key="decision-database",
    value={"content": "数据库选型 PostgreSQL 16", "category": "decision"},
    metadata={"confidence": 0.95, "source_session": session_id},
)

# 检索（Phase 0 Context Prepare 注入，Top-K 条）
results = store.search(("projects", project_id, "memories"), query="数据库", limit=5)
```

**知识元数据**：category（preference / structure / decision / constraint）与 confidence 存放在 Store item 的 value / metadata 字段；旧知识标记过期但保留、过期清理等更新策略为应用层逻辑。

**会话内实时写入**：用户明确说"记住……"时，主 Agent 通过工具内的 `runtime.store.put(...)` 实时写入（Store 经 `ToolRuntime` 注入工具）。

### 6.3 检索策略：语义检索为可选增强

| 用户配置 | 检索方式 |
|----------|---------|
| 配置了 embedding 模型 | 构造 Store 时传入 `IndexConfig(embed=..., dims=...)`，`search(query=...)` 返回按向量相似度排序的结果（语义检索） |
| 未配置 embedding 模型 | 退化为内容过滤检索（`search(filter=...)` 关键词/元数据匹配），零额外配置，功能可用 |

- **embedding 模型为可选项**，在 Provider 设置中单独配置，支持任意 OpenAI 兼容 embedding 端点（如 OpenAI `text-embedding-3-small`、硅基流动）
- 未配置时不阻塞记忆功能——关键词过滤检索在记忆条目量不大时效果足够
- 上下文面板的"记忆注入视图"标注当前检索模式（语义 / 关键词），方便用户理解检索质量差异
- 检索结果注入 Phase 0 的 State，每会话 Top-K 条

### 6.4 B 层记忆提取

- **功能开关**：默认关闭，用户手动开启
- **提取 Agent**：专用记忆提取 Agent（自定义实现——Store 只负责存取，"如何从会话摘要提炼知识"仍需自行构建），默认使用主对话模型
- 开启时弹出配置面板，**强烈推荐**用户选择便宜模型（如 DeepSeek-V3、GPT-4o-mini），展示成本对比
- **提取时机**：会话结束自动触发（异步），应用关闭时排队到下次启动
- **提取范围**：使用会话摘要（由上下文压缩模块产出），而非全量对话
- **提取内容**：
  - 用户偏好（"喜欢用 pnpm"、"偏好 TypeScript"）
  - 项目结构（"这是一个 monorepo"）
  - 技术决策（"数据库选型 PostgreSQL"）
  - 约束条件（"必须兼容 Python 3.10+"）
- **知识更新**：旧知识标记为过期但保留，新知识生效；每条知识附带时间戳和置信度
- **提取结果**：不展示给用户（静默写入 Store）
- **降级策略**：提取失败静默跳过，下次重试；连续失败 3 次通知用户

### 6.5 记忆管理

- 用户可在记忆面板中查看、编辑、删除记忆条目（映射到 `store.get` / `store.put` / `store.delete`）
- 支持手动标记"永不遗忘"

---

## 7. 上下文压缩与可视化

### 7.1 压缩策略（分层式）

压缩以 LangChain 内置的 **`SummarizationMiddleware`** 为底座（消息裁剪、摘要生成、裁剪后历史合法性保障均由框架完成），分层策略通过自定义 `@before_model` 中间件叠加实现：

| 消息范围 | 处理方式 |
|----------|---------|
| 近 20 轮 | 保留原文 |
| 20-50 轮 | LLM 摘要（保留关键决策和结论） |
| 50 轮以上 | 结构化事实（做了什么、结果如何） |

- **触发时机**：上下文窗口达到最大窗口的 **85%** 时自动触发（`SummarizationMiddleware` 的 `trigger` 按 token 阈值配置）
- 用户可手动触发压缩并预览结果
- 工具调用结果：保留前 2000 字符 + 智能截断标记
- 用户可 pin 住重要消息（自定义中间件在裁剪时保留 pinned 消息）
- 消息删除使用 LangChain `RemoveMessage` 原生 API——裁剪后历史必须保持合法（如 tool-call 消息必须跟随其 tool 结果、历史须以 user 消息开头等约束由框架保障）

### 7.2 上下文可视化

基于 LangChain `stream_events(version="v3")` 的投影机制：

| 面板 | 内容 | 数据来源 |
|------|------|---------|
| **Token 消耗图** | 上下文窗口使用率、各分区占比 | `message.output` 的 usage metadata |
| **上下文依赖图** | 当前回复引用了哪些历史消息 | `stream.values` 的 State 快照 |
| **记忆注入面板** | 当前会话注入了哪些记忆条目、检索模式（语义/关键词） | B 层记忆 `store.search` 结果 |
| **压缩过程面板** | 哪些消息被压缩/摘要、前后对比 | V2 功能 |

- 上下文面板作为侧边栏，用户可切换视图
- 多 Agent 场景：默认展示主 Agent 上下文，下拉切换查看任意子 Agent

### 7.3 多 Agent 场景的上下文展示

- 子 Agent 在主对话中展示为**可展开卡片**（名称、耗时、token 消耗）
- 点击展开：子 Agent 的完整思维链 + 工具调用 + 上下文消耗
- 子 Agent 执行详情在主 Agent 上下文中只占一个摘要条目

---

## 8. Skill 系统

### 8.1 标准兼容性

本应用的 Skill 系统遵循 **[Agent Skills 开放标准](https://agentskills.io)**（由 Anthropic 发布，ZCode、Claude Code、Cursor、GitHub Copilot 等 40+ 产品已采用）。这意味着：

- 社区已有的 Skill 可直接导入使用
- 本应用创建的 Skill 可在其他兼容工具中使用
- 遵循标准的渐进式加载和目录结构约定

### 8.2 Skill 定义格式

一个 Skill 是一个**目录**，包含 `SKILL.md` 文件。目录名必须与 `name` 字段匹配（kebab-case）：

```
python-best-practices/
├── SKILL.md          # 必需：元数据 + 指令
├── scripts/          # 可选：可执行脚本
├── references/       # 可选：按需加载的参考文档
└── assets/           # 可选：模板、图片、数据文件
```

**SKILL.md 格式**：YAML frontmatter + Markdown body。

**必需字段**：

| 字段 | 约束 |
|------|------|
| `name` | 1-64 字符，仅小写字母、数字、连字符。不能以连字符开头/结尾，不能有连续连字符。必须与目录名一致。 |
| `description` | 1-1024 字符。描述 Skill 做什么**以及何时使用**。这是 LLM 判断是否触发 Skill 的唯一依据，写得越具体，触发越准确。 |

**可选标准字段**：

| 字段 | 约束 |
|------|------|
| `license` | 许可证名称或引用 |
| `compatibility` | 1-500 字符。环境要求（产品、系统包、网络访问等） |
| `metadata` | 键值对 map，用于自定义属性 |
| `allowed-tools` | 空格分隔的预批准工具列表（实验性） |

**示例**：

```yaml
---
name: python-best-practices
description: |
  Python 编码最佳实践，包括类型注解、异常处理、测试模式。
  当用户编写或审查 Python 代码时使用此 Skill，特别是涉及
  函数设计、错误处理、类型系统时。
license: MIT
compatibility: 需要 Python 3.10+
metadata:
  category: language
  tags: python, typing, testing
---

# Python 最佳实践

## 类型注解
- 所有函数参数和返回值必须标注类型
- 使用 `from __future__ import annotations` 延迟求值

## 异常处理
- 永远不要使用裸 `except:`
- 自定义异常应继承自项目基类

## 参考文档
- 详细的类型注解指南见 `references/typing-guide.md`
- 测试模式见 `references/testing-patterns.md`
```

### 8.3 渐进式加载（三层模型）

Skills 分三层加载，最大限度节省上下文 token：

| 层级 | 内容 | Token 消耗 | 加载时机 |
|------|------|:---:|------|
| **Layer 1: 元数据** | `name` + `description` | ~100 token/Skill | 应用启动时加载所有已发现 Skill 的元数据，注入 System Prompt |
| **Layer 2: 指令** | `SKILL.md` 完整 body | ~500-5000 token | LLM 根据 description 判断 Skill 相关后，自动加载完整 body 到上下文 |
| **Layer 3: 资源** | `references/`、`scripts/`、`assets/` | 按需 | LLM 在指令中看到引用后，按需读取具体文件 |

**关键设计**：Layer 1→2 的触发**不需要 `use_skill` 工具**。LLM 在 System Prompt 中看到所有 Skill 的 `description`，自主判断是否需要某个 Skill。当它决定需要时，框架自动将该 Skill 的完整 body 注入上下文。这与标准一致——Skill 是"上下文增强"，不是"工具调用"。

### 8.4 与标准的关键差异说明

| 维度 | 标准规范 | 本应用 |
|------|---------|--------|
| 触发机制 | LLM 阅读 description 自主决定 | 同标准，不额外引入工具 |
| 目录结构 | 目录 + SKILL.md | 同标准 |
| 必需字段 | `name` + `description` | 同标准 |
| `triggers` 字段 | 不存在 | 不用——`description` 就是触发器 |
| `when_to_use` | Claude Code 扩展 | 支持作为可选扩展字段，但不强制 |
| 资源目录 | `scripts/`、`references/`、`assets/` | 同标准 |
| 发现路径 | `~/.agents/skills/`（跨工具） | 支持标准路径 + `~/.zeek/skills/`（用户级）+ `.zeek/skills/`（项目级） |

### 8.5 Skill 发现与优先级

遵循标准的多层发现顺序（后发现的同名 Skill 会覆盖先发现的）：

1. 应用内置 Skill（最低优先级，不可修改）
2. 用户级 `~/.agents/skills/`（跨工具通用，兼容其他 Agent 应用）
3. 用户级 `~/.zeek/skills/`（ZeekAgent 专用，优先级高于跨工具目录）
4. 项目级 `.zeek/skills/`（可 Git 版本控制）
5. 项目级 `.agent/skills/`（兼容旧项目，优先级最低）
6. Plugin 中的 Skill（`plugin-name/skill-name` 命名空间）

同名 Skill 按优先级覆盖，高优先级覆盖低优先级。用户可在 UI 中查看覆盖关系。

### 8.6 Skill 管理

- **浏览**：Skill 面板显示所有已发现 Skill，标注来源（内置/用户/项目/Plugin）
- **启用/禁用**：用户可禁用特定 Skill，禁用的 Skill 元数据不再注入 System Prompt
- **创建**：提供 Skill 创建向导，自动生成标准格式的目录和 SKILL.md
- **导入**：支持本地目录导入和 Git 仓库导入
- **验证**：导入时自动校验 `name` 格式、`description` 长度、目录结构是否符合标准

---

## 9. MCP 管理

### 9.1 传输协议

MCP 支持两种标准传输方式，本应用两种都支持：

| 传输方式 | 协议 | 适用场景 | 配置方式 |
|----------|------|---------|---------|
| **stdio** | 子进程 stdin/stdout | 本地 MCP 服务器（如本地数据库、文件系统） | `command` + `args` + `env` |
| **Streamable HTTP** | HTTP POST + 可选 SSE | 远程 MCP 服务器（如团队共享服务、SaaS API） | `url` + `headers` |

> Streamable HTTP 是 MCP 协议 `2025-03-26` 版本引入的标准远程传输方式，替代了旧的 HTTP+SSE 传输。本应用优先支持 Streamable HTTP，同时向下兼容旧版 HTTP+SSE 端点。

### 9.2 MCP 服务器配置

配置文件为 `.zeek/mcp.json`，格式兼容 Claude Desktop 的 `mcpServers` 结构，同时扩展了远程服务器的完整配置项。

#### 本地服务器（stdio）

```json
{
  "mcpServers": {
    "postgres": {
      "type": "stdio",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-postgres"],
      "env": {
        "DATABASE_URL": "postgresql://localhost:5432/mydb"
      }
    },
    "filesystem": {
      "type": "stdio",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/allowed/dir"],
      "cwd": "/path/to/working/dir"
    },
    "brave-search": {
      "type": "stdio",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-brave-search"],
      "env": {
        "BRAVE_API_KEY": "$BRAVE_API_KEY"
      }
    }
  }
}
```

| 字段 | 必需 | 说明 |
|------|:---:|------|
| `type` | 是 | `"stdio"` |
| `command` | 是 | 可执行文件路径（支持 `npx`、`uvx`、`python` 等） |
| `args` | 否 | 命令行参数列表 |
| `env` | 否 | 环境变量，支持 `$VAR` 或 `${VAR}` 引用系统环境变量 |
| `cwd` | 否 | 工作目录 |

#### 远程服务器（Streamable HTTP）

```json
{
  "mcpServers": {
    "team-database": {
      "type": "streamable-http",
      "url": "https://mcp.example.com/database",
      "headers": {
        "Authorization": "Bearer eyJhbGciOiJIUzI1NiIs..."
      },
      "description": "团队共享的数据库查询服务"
    },
    "github-enterprise": {
      "type": "streamable-http",
      "url": "https://github.example.com/mcp",
      "auth": {
        "type": "oauth2",
        "authorization_url": "https://github.example.com/oauth/authorize",
        "token_url": "https://github.example.com/oauth/token",
        "scopes": ["repo", "read:org"]
      },
      "description": "企业 GitHub MCP 服务"
    },
    "cloud-api": {
      "type": "streamable-http",
      "url": "https://mcp.cloud-provider.com/api",
      "headers": {
        "X-API-Key": "$CLOUD_API_KEY"
      },
      "description": "云服务商 API 网关"
    }
  }
}
```

| 字段 | 必需 | 说明 |
|------|:---:|------|
| `type` | 是 | `"streamable-http"`（或 `"sse"` 用于旧版 HTTP+SSE） |
| `url` | 是 | MCP 端点 URL，如 `https://example.com/mcp` |
| `headers` | 否 | 静态 HTTP 头，支持 `$VAR` 环境变量引用。用于 Bearer Token、API Key 等简单认证 |
| `auth` | 否 | OAuth 2.1 认证配置（见 9.3 节）。与 `headers` 互斥——`headers` 用于简单认证，`auth` 用于 OAuth 流程 |
| `description` | 否 | 服务器用途描述，在 UI 面板中展示 |

#### 向后兼容：旧版 HTTP+SSE

```json
{
  "mcpServers": {
    "legacy-server": {
      "type": "sse",
      "url": "https://legacy.example.com/sse",
      "headers": {
        "Authorization": "Bearer $TOKEN"
      }
    }
  }
}
```

当 `type` 为 `"sse"` 时，应用使用旧的 HTTP+SSE 传输协议。当 `type` 省略时，应用根据有无 `command` 字段自动判断——有 `command` 则为 stdio，有 `url` 则为 Streamable HTTP。

### 9.3 远程服务器认证

远程 MCP 服务器支持三种认证方式：

#### 方式一：静态 Bearer Token / API Key（最简单）

```json
{
  "github-mcp": {
    "type": "streamable-http",
    "url": "https://mcp.example.com/github",
    "headers": {
      "Authorization": "Bearer $GITHUB_TOKEN"
    }
  }
}
```

适用于个人 Access Token 或 API Key。Header 值支持 `$ENV_VAR` 引用系统环境变量。应用在每次 HTTP 请求中自动附加这些 Header。

#### 方式二：OAuth 2.1 授权码流程（企业级）

```json
{
  "enterprise-db": {
    "type": "streamable-http",
    "url": "https://mcp.enterprise.com/db",
    "auth": {
      "type": "oauth2",
      "authorization_url": "https://auth.enterprise.com/authorize",
      "token_url": "https://auth.enterprise.com/token",
      "scopes": ["read", "write"],
      "client_id": "agenttalk-app",
      "pkce": true
    }
  }
}
```

| 字段 | 必需 | 说明 |
|------|:---:|------|
| `type` | 是 | `"oauth2"` |
| `authorization_url` | 是 | OAuth 授权端点 |
| `token_url` | 是 | OAuth Token 交换端点 |
| `scopes` | 否 | 请求的权限范围 |
| `client_id` | 否 | 预注册的客户端 ID |
| `pkce` | 否 | 是否使用 PKCE（默认 `true`，推荐） |

OAuth 认证流程：
1. 用户添加远程 MCP 服务器配置后，点击"连接"
2. 应用自动发现服务器的 `resource_metadata`（如果服务器返回 401 则按 RFC 9728 获取）
3. 应用打开系统浏览器，用户完成 OAuth 授权
4. 授权成功后，应用获得 Access Token + Refresh Token，加密存储在本地
5. 后续请求自动附加 `Authorization: Bearer <token>`
6. Token 过期时自动使用 Refresh Token 刷新，无需用户重新授权

#### 方式三：无认证（内网服务器）

```json
{
  "internal-tools": {
    "type": "streamable-http",
    "url": "http://localhost:9000/mcp"
  }
}
```

适用于内网或本地开发环境。不配置 `headers` 和 `auth` 时，应用不附加任何认证信息。

### 9.4 生命周期管理

- **按需启动**（stdio 服务器）：首次使用某个 MCP 工具时启动服务器进程
- **连接复用**（远程服务器）：Streamable HTTP 连接在会话期间保持活跃，支持 `Mcp-Session-Id` 会话管理
- **空闲超时**：空闲超时自动关闭（stdio 服务器进程终止，远程服务器断开 HTTP 连接）
- **会话级实例**：每个会话独立 MCP 连接（本地服务器独立进程，远程服务器独立 Session）
- **健康检查**：心跳机制检测连接状态
  - stdio：定期检查子进程是否存活
  - Streamable HTTP：发送 `ping` 请求检测响应
- 断开时 UI 面板显示红色状态，Agent 调用工具时提示用户

### 9.5 工具管理

- MCP 服务器连接后，工具列表自动通过 `tools/list` 协议获取
- 用户可在 UI 中禁用特定工具（如某 MCP 服务器提供 20 个工具，只启用 3 个）
- Agent 调用不可用 MCP 工具时提示用户
- 远程服务器断连后，其工具自动从可用工具列表中移除

### 9.6 安全

- 首次连接 MCP 服务器时展示其声明的工具列表，用户确认后可用
- 远程服务器必须使用 HTTPS（`localhost` 除外）
- 本地服务器（stdio）的环境变量支持 `$VAR` 引用，避免明文密钥写入配置文件
- OAuth Token 和 Refresh Token 加密存储在本地，不同步到云端
- MCP 工具仅主 Agent 可用（V1），子 Agent 不可调用 MCP 工具

### 9.7 LangGraph 集成：配置解析与工具加载

本应用使用 LangChain 官方的 `langchain-mcp-adapters` 库将 MCP 服务器转换为 LangGraph 可用的工具。该库提供了 `MultiServerMCPClient`——一个统一的客户端抽象，支持 stdio 和 Streamable HTTP 两种传输方式。

#### 配置格式映射

我们的 `.zeek/mcp.json` 与 `MultiServerMCPClient` 的配置格式存在细微差异，需要一层轻量映射：

| 我们的配置字段 | MultiServerMCPClient 字段 | 说明 |
|---------------|--------------------------|------|
| `type: "stdio"` | `transport: "stdio"` | 字段名不同 |
| `type: "streamable-http"` | `transport: "http"` | 字段名 + 值都不同 |
| `type: "sse"` | `transport: "sse"` | 字段名不同 |
| `command` / `args` / `env` / `cwd` | 同名字段 | 直接透传 |
| `url` / `headers` | 同名字段 | 直接透传 |
| `auth` (OAuth 2.1) | 无对应字段 | 需自行处理（见下文） |

#### 代码级集成流程

```python
"""
MCP 配置加载与工具注入 — 核心流程

依赖: pip install langchain-mcp-adapters
"""

import json
import os
from pathlib import Path
from typing import Any

from langchain_mcp_adapters.client import MultiServerMCPClient


def load_mcp_config(project_root: str) -> dict:
    """
    从 .zeek/mcp.json 加载 MCP 配置。

    返回原始配置字典，格式与我们的 mcp.json 一致。
    """
    config_path = Path(project_root) / ".zeek" / "mcp.json"
    if not config_path.exists():
        return {"mcpServers": {}}

    with open(config_path) as f:
        config = json.load(f)
    return config


def resolve_env_vars(value: str) -> str:
    """
    解析 $VAR 和 ${VAR} 格式的环境变量引用。

    例如:
      "$BRAVE_API_KEY" → os.environ["BRAVE_API_KEY"]
      "Bearer ${GITHUB_TOKEN}" → "Bearer " + os.environ["GITHUB_TOKEN"]
    """
    import re

    def replacer(match):
        var_name = match.group(1) or match.group(2)
        return os.environ.get(var_name, "")

    return re.sub(r'\$\{(\w+)\}|\$(\w+)', replacer, value)


def map_to_adapter_config(our_config: dict) -> dict:
    """
    将我们的 .zeek/mcp.json 格式映射为 MultiServerMCPClient 期望的格式。

    映射规则:
      type: "stdio"           → transport: "stdio"
      type: "streamable-http" → transport: "http"
      type: "sse"             → transport: "sse"

    对于 headers 中的环境变量引用，执行 resolve_env_vars 替换。
    对于 auth.oauth2，忽略（由独立的 OAuth 流程处理）。
    """

    TYPE_MAP = {
        "stdio": "stdio",
        "streamable-http": "http",
        "sse": "sse",
    }

    adapter_config = {}
    for name, server in our_config.get("mcpServers", {}).items():
        server_type = server.get("type", "stdio")  # 默认 stdio

        entry: dict[str, Any] = {
            "transport": TYPE_MAP.get(server_type, "stdio"),
        }

        if server_type == "stdio":
            # stdio: command + args + env + cwd
            entry["command"] = server["command"]
            if "args" in server:
                entry["args"] = server["args"]
            if "env" in server:
                entry["env"] = {
                    k: resolve_env_vars(v) for k, v in server["env"].items()
                }
            if "cwd" in server:
                entry["cwd"] = server["cwd"]

        else:
            # streamable-http 或 sse: url + headers
            entry["url"] = server["url"]
            if "headers" in server:
                entry["headers"] = {
                    k: resolve_env_vars(v) for k, v in server["headers"].items()
                }

            # OAuth 2.1 认证：header 由 OAuth 流程注入，不在此处配置
            # 实际运行时，在 client 创建前完成 OAuth 授权，
            # 将获得的 access_token 注入到 entry["headers"]["Authorization"]

        adapter_config[name] = entry

    return adapter_config


async def create_mcp_client(project_root: str) -> MultiServerMCPClient:
    """
    创建 MultiServerMCPClient 实例，加载所有 MCP 服务器。

    这是对话会话初始化时调用的核心函数。
    返回的 client 可以直接用于获取工具列表。
    """
    raw_config = load_mcp_config(project_root)
    adapter_config = map_to_adapter_config(raw_config)

    # 处理 OAuth 2.1 认证（如果有配置 auth 字段的服务器）
    for name, server in raw_config.get("mcpServers", {}).items():
        if "auth" in server and server["auth"]["type"] == "oauth2":
            # 检查本地是否有缓存的 token
            token = await load_cached_token(project_root, name)
            if token is None or is_token_expired(token):
                # 启动 OAuth 授权流程，获取新 token
                token = await run_oauth_flow(server["auth"])
                await save_cached_token(project_root, name, token)

            # 将 token 注入到 adapter 配置的 headers 中
            if name in adapter_config:
                adapter_config[name].setdefault("headers", {})
                adapter_config[name]["headers"]["Authorization"] = f"Bearer {token['access_token']}"

    client = MultiServerMCPClient(adapter_config)
    return client


async def load_mcp_tools_for_agent(
    project_root: str,
    disabled_tools: set[str] | None = None,
) -> list:
    """
    会话初始化时调用：加载所有 MCP 工具，过滤掉用户禁用的工具。

    返回的 tools 列表可以直接传给:
      - model.bind_tools(tools)
      - create_agent(model, tools)
      - ToolNode(tools)
    """
    client = await create_mcp_client(project_root)
    all_tools = await client.get_tools()

    disabled = disabled_tools or set()
    return [t for t in all_tools if t.name not in disabled]


# ═══════════════════════════════════════════════════════════════════════
# 在 LangGraph 图中使用 MCP 工具的完整示例
# ═══════════════════════════════════════════════════════════════════════

async def build_agent_with_mcp(project_root: str, model, base_tools: list):
    """
    构建包含 MCP 工具的完整 Agent。

    这是在对话会话启动时执行的初始化逻辑。
    """
    from langgraph.prebuilt import create_react_agent

    # 1. 加载 MCP 工具
    mcp_tools = await load_mcp_tools_for_agent(project_root)

    # 2. 合并内置工具和 MCP 工具
    all_tools = base_tools + mcp_tools

    # 3. 创建 Agent
    agent = create_react_agent(model, all_tools)

    return agent
```

#### OAuth 2.1 认证流程

对于配置了 `auth.type: "oauth2"` 的远程 MCP 服务器，认证流程如下：

```
1. 用户首次连接 → 弹出系统浏览器
2. 用户在浏览器中完成 OAuth 授权
3. 授权服务器回调 → 应用获得 authorization_code
4. 应用用 code 交换 access_token + refresh_token
5. token 加密存储到本地 (~/.zeek/credentials/tokens.db)
6. 后续请求自动附加 Authorization: Bearer <access_token>
7. access_token 过期 → 用 refresh_token 静默刷新
8. refresh_token 也过期 → 通知用户重新授权
```

`MultiServerMCPClient` 本身不处理 OAuth 流程——它只接受配置好的 `headers`。因此 OAuth 认证在 `create_mcp_client()` 中独立处理：在创建 `MultiServerMCPClient` 之前完成 Token 获取，将 `Authorization` header 注入到 adapter 配置中。

#### 工具生命周期

```
应用启动 → 创建 MultiServerMCPClient → 调用 client.get_tools()
  │
  ├─ stdio 服务器: 启动子进程 → 初始化 MCP 会话 → 调用 tools/list → 返回工具列表
  │
  └─ Streamable HTTP 服务器: 发起 HTTP POST → 初始化会话 → 调用 tools/list → 返回工具列表

Agent 运行时:
  │
  ├─ Agent 调用 MCP 工具 → MultiServerMCPClient 执行工具调用
  │     ├─ stdio: 复用已有进程（同一 session）
  │     └─ HTTP: 发送 POST 请求到 /mcp 端点
  │
  └─ 工具调用返回 → Agent 继续推理

会话结束：
  ├─ stdio: 终止子进程
  └─ HTTP: 发送 DELETE 或关闭连接（释放 Mcp-Session-Id）
```

---

## 10. Plugin 系统

### 10.1 定义

- Plugin = MCP 服务器配置 + Skill 集合 + 工作流模板的组合包
- 不修改应用本身的机制或 UI

### 10.2 分发方式（V1）

- Git 仓库导入：用户分享链接，应用解析导入
- 本地文件包导入

### 10.3 依赖管理

- Plugin 声明 `requirements` 字段（Python 版本、依赖包等）
- 首次加载时自动检测并安装依赖，用户确认后执行

### 10.4 命名空间

- 冲突解决：`plugin-name/skill-name`
- 未指定命名空间时默认使用当前激活的 Plugin

### 10.5 未来规划

- V2：内置 Plugin 市场（官方 + 社区）
- V2：Plugin 版本管理和自动更新

---

## 11. 安全模型

### 11.1 权限分层

| 级别 | 工作区内 | 工作区外 | 说明 |
|------|:---:|:---:|------|
| **工作区只读** | 仅读 | 需确认 | 读取文件、搜索、git status 等 |
| **工作区完全权限** | 读写免确认 | 需确认 | Build Agent 的默认权限 |
| **完全权限** | 读写免确认 | 读写免确认 | 最高权限，高危操作仍需确认 |

> **注意**：Plan Agent 使用的是"工作区只读"权限，其 `.plan/` 目录的写入能力是通过工具级别的路径限制实现的（`write_file` 工具额外绑定 `.plan/` 目录白名单），而非一种独立的权限层级。权限层级只有三种，Agent 的具体行为由权限层级 + 工具配置共同决定。

### 11.2 高危操作清单

无论何种权限级别，以下操作**始终需要用户确认**：

| 操作 | 说明 |
|------|------|
| 大范围删除（`rm -rf`、批量删除） | 不可逆的大规模文件删除 |
| 修改系统配置（`/etc/hosts`、注册表、环境变量） | 影响系统行为 |
| 安装系统级软件包（`apt install`、`brew install`） | 修改系统环境 |
| 外发网络请求到非白名单域名 | 数据泄露风险 |
| `git push --force` 到 main/master | 不可逆的远程仓库破坏 |
| 读取敏感目录（`~/.ssh/`、`~/.aws/`） | 凭证泄露风险 |
| 修改 `.zeek/` 目录下的配置文件 | 防止 Agent 自修改权限 |

### 11.3 批准持久化

- **粒度分级**：
  - 会话级：当前会话有效
  - 项目级：该项目所有会话有效（跨会话）
  - 用户级：所有项目有效
- **操作指纹**：命令 + 目标路径 + 参数的哈希
- 同一指纹的重复操作自动放行
- 不同参数或不同目标仍需确认
- 用户可在批准管理面板中查看、撤销批准

### 11.4 工作流权限

- 工作流可统一设置所有节点的权限
- 也可单独设置某个节点的权限
- 权限分层与对话模式一致

---

## 12. 工具系统

### 12.1 内置工具全集

#### 文件操作
| 工具 | 用途 | 权限 |
|------|------|:---:|
| `read_file` | 读取文件内容 | 读 |
| `write_file` | 创建/覆盖文件 | 写 |
| `edit_file` | 精确字符串替换 | 写 |
| `list_directory` | 列出目录内容 | 读 |
| `search_files` | 文件名搜索（glob 模式，遵循 `.gitignore`） | 读 |
| `search_content` | 文件内容搜索（基于 **ripgrep**，遵循 `.gitignore`） | 读 |

> **代码搜索实现选型**：`search_content` 基于 **ripgrep**（`rg`）而非 GNU grep。选择理由：
> 1. **速度**：Rust 实现 + 自动并行搜索，大型代码库上比 grep 快 10-100 倍
> 2. **智能过滤**：默认遵循 `.gitignore`，自动跳过 `node_modules`、`dist`、`.venv` 等无关目录——这正是 Coding Agent 最需要的（grep 会把这些目录全部搜一遍）
> 3. **正则兼容**：语法与 grep 基本兼容，LLM 生成的模式无需转换
> 4. **跨平台**：单二进制文件，Windows/macOS/Linux 行为一致
>
> `search_files` 使用 Python 的文件遍历 + `fnmatch`/`pathspec` 库实现，同样遵循 `.gitignore`。

#### ripgrep 二进制的构建与分发方案（路线 A：单体 wheel 全平台打包）

Python 生态没有 npm 式的 postinstall 机制——pip 安装 wheel 时不执行任何脚本，因此二进制**必须在构建时进包**，不能安装时下载。方案如下：

**二进制来源**：不自行编译（免 Rust 工具链），直接使用 [BurntSushi/ripgrep](https://github.com/BurntSushi/ripgrep) GitHub Release 的官方预编译产物。Linux 使用 **musl 静态链接**版本——一个二进制通吃所有发行版，无需区分 glibc 版本。平台矩阵：

```
src/_vendor/rg/
├── windows-x64/rg.exe       # x86_64-pc-windows-msvc
├── macos-x64/rg             # x86_64-apple-darwin
├── macos-arm64/rg           # aarch64-apple-darwin
├── linux-x64/rg             # x86_64-unknown-linux-musl（静态链接）
├── linux-arm64/rg           # aarch64-unknown-linux-musl（可选）
├── LICENSE-MIT              # 合规：附带上游许可证（MIT/Unlicense 双许可，允许再分发）
├── UNLICENSE
├── VERSION                  # vendoring 的 rg 版本号
└── README.md                # 注明上游 URL、版本、下载日期（安全审计要求）
```

**打包方式**：单个 wheel 包含全部平台二进制（约 12-18 MB），运行时按 `platform` 自选。ZeekAgent 是应用而非库，wheel 本身已捆绑 LangGraph 等依赖，十几 MB 在可接受范围内；这换取了单一流水线、离线安装、无 wheel 平台标签维护成本。

```toml
[tool.setuptools.package-data]
"zeekagent._vendor.rg" = ["**/rg", "**/rg.exe", "LICENSE*", "UNLICENSE", "VERSION"]
```

**构建自动化**（GitHub Actions）：CI 脚本从 GitHub Release 下载固定版本（`RG_VERSION` 锁定，升级需人工审查）的各平台二进制，解压到 `_vendor/rg/` 对应目录，`chmod +x` 保留可执行位（wheel 会保留权限位并在安装时还原），然后正常构建 wheel。

**运行时二进制定位**：

```python
import platform
from importlib.resources import files

def rg_binary_path() -> Path:
    system = platform.system().lower()      # windows | darwin | linux
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    key = f"{'macos' if system == 'darwin' else system}-{arch}"
    exe = files("zeekagent._vendor.rg") / key / ("rg.exe" if system == "windows" else "rg")
    return Path(str(exe))
```

**三级回退**：

1. 包内 vendored 二进制（正常路径）
2. 系统 PATH 中的 `rg`（vendored 二进制损坏时的逃生门，如 Windows 杀毒软件误杀 `.exe`）
3. 纯 Python 降级实现（`pathspec` + 逐文件正则，慢但功能保底）

若未来 ZeekAgent 拆分为独立的 PyPI 库发布，再迁移到分平台 wheel 方案（每个平台一个 wheel + `wheel tags` 改写平台标签，即 PyPI `ripgrep` 包的做法）。

#### Shell
| 工具 | 用途 | 权限 |
|------|------|:---:|
| `run_shell` | 执行 shell 命令 | 执行 |

#### Git
| 工具 | 用途 | 权限 |
|------|------|:---:|
| `git_status` | 工作区状态 | 读 |
| `git_diff` | 查看变更 | 读 |
| `git_log` | 提交历史 | 读 |
| `git_commit` | 提交 | 写 |
| `git_push` | 推送 | 写/网络 |
| `git_pull` | 拉取 | 网络 |

#### 网络/研究
| 工具 | 用途 | 权限 |
|------|------|:---:|
| `web_search` | 搜索网页 | 网络 |
| `web_fetch` | 获取网页内容 | 网络 |

#### Agent 专用
| 工具 | 用途 | 可用者 |
|------|------|--------|
| `delegate_task` | 委托子 Agent 执行任务 | 仅主 Agent |
| `use_skill` | 加载 Skill 到上下文 | 主 Agent + 子 Agent |
| `run_workflow` | 执行预定义工作流 | 仅主 Agent |

#### MCP 工具（动态）
| 来源 | 用途 | 可用者 |
|------|------|--------|
| 用户配置的 MCP 服务器 | 数据库、外部 API 等 | 仅主 Agent（V1） |

### 12.2 权限矩阵

| 工具 | Build | Plan | code-reviewer | architect | tester | researcher | devops |
|------|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `read_file` | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |
| `write_file` | ✅ | `.plan/` | ❌ | ❌ | ✅ | ❌ | ✅ |
| `edit_file` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| `list_directory` | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |
| `search_files` | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |
| `search_content` | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |
| `run_shell` | ✅ | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ |
| `git_status` | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| `git_diff` | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| `git_log` | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `git_commit` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `git_push/pull` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `web_search` | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ❌ |
| `web_fetch` | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ❌ |
| `delegate_task` | ✅ | ✅* | ❌ | ❌ | ❌ | ❌ | ❌ |
| `use_skill` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| MCP 工具 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |

> *Plan 模式下 `delegate_task` 只能调用只读子 Agent（researcher、code-reviewer、architect）

---

## 13. 命令系统

### 13.1 内置命令

| 命令 | 说明 |
|------|------|
| `/plan` | 切换到 Plan 模式 |
| `/build` | 切换到 Build 模式 |
| `/model <name>` | 切换模型 |
| `/tree` | 查看会话树 |
| `/fork` | 从当前消息分叉 |
| `/export` | 导出会话 |
| `/clear` | 清空上下文 |
| `/help` | 帮助 |
| `/agents` | 查看可用 Agent（主 Agent + 子 Agent） |
| `/skills` | 查看可用 Skill |
| `/mcp` | 查看 MCP 服务器状态 |
| `/permissions` | 查看当前权限级别和批准记录 |

### 13.2 交互

- 输入 `/` 时弹出自动补全面板，展示命令名称和描述
- 支持自定义命令（通过扩展机制）

---

## 14. 扩展机制

### 14.1 设计原则

- 采用 Python 插件机制（`entry_points` / `pluggy`）
- 前端扩展通过插槽机制注入 UI 组件

### 14.2 扩展能力

- 注入新的工具
- 注入新的 Agent 模式
- 注入新的命令
- 注入新的 UI 面板/视图
- 注入新的节点类型（工作流模式）

### 14.3 与 Plugin 的关系

- **Extension**：面向开发者的底层扩展点，通过 Python 代码注入能力
- **Plugin**：面向用户的打包概念（MCP + Skill 组合），普通用户无需关心 Extension
- V1 先做 Plugin 机制，Extension 预留接口

---

## 15. 存储架构

### 15.1 文件系统

#### 项目级配置（`.zeek/` 目录）

```
.zeek/
├── config.yaml            # 项目级配置（Provider 覆盖、默认模型等）
├── mcp.json               # MCP 服务器配置
├── zeek.db               # SQLite 数据库
├── agents/                # Agent 定义
│   ├── builtin/           # 内置 Agent（只读）
│   │   ├── build.yaml
│   │   ├── plan.yaml
│   │   ├── code-reviewer.yaml
│   │   ├── architect.yaml
│   │   ├── tester.yaml
│   │   ├── researcher.yaml
│   │   └── devops.yaml
│   └── my-agent.yaml      # 用户自定义 Agent
├── skills/                # 项目级 Skill
│   └── python-guide.md
├── plans/                 # Plan 模式产出的计划文档
│   └── 2026-09-04-refactor.md
└── workflows/             # 工作流定义
    └── ci-pipeline.yaml
```

#### 用户级配置（`~/.zeek/` 目录）

```
~/.zeek/
├── config.yaml            # 用户级配置（Provider 定义、API Key 引用等）
├── agents/                # 用户级 Agent 定义（跨项目复用）
│   └── my-global-agent.yaml
├── skills/                # 用户级 Skill
│   └── my-skill/
│       └── SKILL.md
├── mcp.json               # 用户级 MCP 服务器（全局可用）
├── credentials/           # 加密存储的 API Key 和 OAuth Token
│   └── tokens.db
├── extensions/            # 用户级扩展
│   └── my-extension.py
├── history/               # 用户级会话历史（当不使用项目级 SQLite 时）
└── cache/                 # 缓存数据
```

#### 兼容性说明

ZeekAgent 同时支持读取以下目录的 Skill，确保与已有生态兼容：

| 目录 | 优先级 | 说明 |
|------|:---:|------|
| `~/.agents/skills/` | 中 | 跨工具标准路径，与 Claude Code、Cursor、ZCode 等共享 |
| `~/.zeek/skills/` | 高 | ZeekAgent 专用，优先级高于跨工具目录 |
| `.zeek/skills/` | 高 | 项目级 Skill |
| `.agent/skills/` | 低 | 兼容旧项目，优先级最低 |

这种设计意味着：用户可以将 Skill 放在 `~/.agents/skills/` 下，所有兼容的 Agent 工具都能使用；同时 ZeekAgent 可以在 `~/.zeek/` 下放置专用配置，互不冲突。

### 15.2 SQLite 数据库（`zeek.db`）

#### 核心表

```sql
-- 项目
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    root_path TEXT NOT NULL UNIQUE,
    name TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

-- 会话
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    title TEXT,
    mode TEXT DEFAULT 'build',  -- build | plan | sim
    parent_session_id TEXT REFERENCES sessions(id),
    fork_point_message_id TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

-- 消息（全量对话记录）
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL,  -- user | assistant | tool | system
    agent_name TEXT,     -- 主 Agent 或子 Agent 名称
    content_json TEXT NOT NULL,  -- JSON: {text, tool_calls[], reasoning, ...}
    token_count INTEGER,
    created_at TEXT DEFAULT (datetime('now'))
);

-- B 层结构化记忆：由 LangGraph SqliteStore 自动创建和管理自己的表
-- （store 表 + 可选的向量索引表），应用不手写记忆表 Schema。
-- 记忆以 namespace ("projects", <id>, "memories") / ("users", <id>, "memories") 组织。

-- 批准记录
CREATE TABLE approvals (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,  -- session | project | user
    scope_id TEXT NOT NULL,  -- session_id / project_id / 'global'
    fingerprint TEXT NOT NULL,  -- 操作指纹哈希
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    granted_at TEXT DEFAULT (datetime('now')),
    expires_at TEXT
);

-- 全文搜索（消息）
CREATE VIRTUAL TABLE messages_fts USING fts5(
    text_content,
    content='messages',
    content_rowid='rowid'
);

-- LangGraph Checkpoint（由 SqliteSaver 管理）
CREATE TABLE checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    state BLOB,
    metadata TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (thread_id, checkpoint_id)
);
```

---

## 16. 错误处理与恢复

### 16.1 工具调用失败

- 错误信息返回给 Agent，Agent 自行判断如何恢复（重试、换方案、报告用户）
- 不应用层拦截——Agent 有足够的上下文做出最佳决策

### 16.2 模型调用失败

- 自动重试 3 次（指数退避：1s → 2s → 4s）
- 失败后尝试 fallback 模型（用户可配置）
- 再失败则通知用户，暂停等待

### 16.3 工作流节点失败

- 默认**暂停等待用户干预**
- 用户可配置为"跳过该节点继续"或"终止整个工作流"

### 16.4 崩溃恢复

- 通过 LangGraph checkpoint 机制
- 每个节点执行后自动保存 checkpoint
- 应用重启后从最近的 checkpoint 恢复
- Checkpoint 保留最近 N 个，用户可配置

---

## 附录：V1 vs V2 功能边界

### V1 实现

- ✅ 对话模式（Build + Plan 主 Agent）
- ✅ 多 Agent @ 提及（对话中直接 @ 子 Agent）
- ✅ 工作流模式（拖拽画布 + YAML 配置）
- ✅ 5 个内置子 Agent
- ✅ 用户自定义 Agent（主 + 子）
- ✅ 多 Provider 接入（OpenAI Chat / Response + Anthropic Message）
- ✅ 会话树（分叉、恢复、导出）
- ✅ B 层持久化记忆（LangGraph SqliteStore，embedding 语义检索可选）
- ✅ 上下文压缩（分层式、85% 触发）
- ✅ 上下文可视化（Token 消耗、记忆注入）
- ✅ 结构化输出（LangChain 原生支持）
- ✅ 事件流驱动的 UI 渲染
- ✅ Skill 系统（渐进式加载）
- ✅ MCP 管理（按需启动、工具开关）
- ✅ 安全模型（四层权限 + 高危操作确认 + 批准持久化）
- ✅ 命令系统
- ✅ 错误处理与恢复
- ✅ `.zeek/` 目录 + SQLite 存储

### V2 计划

---

#### 🔲 Sim 模式（Pi 风格极简 Agent）

**功能含义**：Sim 是第三种内置主 Agent 模式，其设计哲学借鉴 Pi 的"Primitives, not features"——用最少的 token 开销完成任务，一切不必要的功能都不加载。

**具体设计**：

| 维度 | Build | Plan | Sim |
|------|-------|------|-----|
| System Prompt | 详细（~2000 token） | 中等（~1500 token） | 极简（~300 token） |
| 子 Agent 调用 | 全部 5 个 | 3 个只读 | 0 个（不调用子 Agent） |
| MCP 工具 | 全部可用 | 不可用 | 不可用 |
| Skill 加载 | 渐进式 | 渐进式 | 不加载 Skill |
| 工具集 | 完整 | 只读 + `.plan/` | 最小集（read_file, write_file, edit_file, run_shell, search_content） |
| 上下文注入 | 记忆 + Skill 索引 + 项目结构 | 记忆 + Skill 索引 + 项目结构 | 仅项目结构 |
| 阶段流程 | 完整 6 阶段 | 完整 6 阶段 | 跳过 Intent Analyze 和 Verify，直接 Execute → Response |

**设计目标**：
- 简单任务用最少的 token 完成（如"把 `foo` 改成 `bar`"不应该消耗 5000 token 的 System Prompt）
- 不需要关闭 MCP 或 Skill 就能快速切换——Sim 模式自动跳过所有重型注入
- 适合快速迭代场景：用户频繁发送小修改请求，每个请求的 token 开销极低

**架构预留**：V1 的模式注册表设计为可扩展的，Sim 模式在 V2 只需注册一个新的模式处理器，核心引擎无需改动。

---

#### 🔲 工作流模板市场（内置浏览器）

**功能含义**：在应用内部提供一个可浏览、搜索、一键安装的工作流模板市场，用户无需离开应用就能发现和使用社区共享的工作流。

**具体设计**：

- **市场分层**：
  - **官方精选**：团队审核过的高质量模板，覆盖常见场景（CI/CD、代码审查流水线、自动化测试、数据库迁移、文档生成）
  - **社区市场**：用户自主发布，有评分系统（星数）、评论、下载量、更新时间
  - **私有空间**：团队内部共享，不公开

- **模板详情页**：
  - 工作流预览图（Mermaid 渲染的图结构）
  - 节点列表和功能说明
  - 依赖声明（需要的 MCP 服务器、Skill、最低权限级别）
  - 作者信息、版本历史、更新日志
  - 用户评论和使用案例

- **一键安装**：
  - 点击安装后自动解析依赖
  - 如果缺少 MCP 服务器或 Skill，弹出配置向导引导用户设置
  - 权限声明面板——展示模板需要的所有权限，用户逐项确认
  - 安装后的工作流存入 `.zeek/workflows/` 目录

- **发布流程**：
  - 用户在本地调试好工作流后，右键 → "发布到市场"
  - 填写元数据（名称、描述、标签、截图）
  - 声明依赖和权限
  - 社区模板自动发布，官方精选需要审核

---

#### 🔲 Plugin 版本管理和自动更新

**功能含义**：Plugin 引入后，需要有完整的版本管理生命周期——安装、更新、回滚、卸载，以及依赖冲突解决。

**具体设计**：

- **版本号规范**：遵循 SemVer（`major.minor.patch`），Plugin 的 `plugin.yaml` 声明版本

- **更新检测**：
  - 定期检查 Git 仓库是否有新版本（通过 tag 或 release）
  - 应用启动时静默检查，有新版本时在 Plugin 面板显示更新提示
  - 用户可选择"立即更新"、"稍后提醒"、"跳过此版本"

- **更新策略**：
  - **兼容更新**（patch/minor）：自动更新，不需用户确认
  - **破坏性更新**（major）：弹出变更日志，用户确认后更新
  - **回滚**：保留上一个版本的备份，一键回滚

- **依赖管理**：
  - Plugin 声明对其他 Plugin 的依赖（如 `requires: ["database-mcp@^1.0"]`）
  - 安装时自动解析依赖树，缺失的依赖提示用户安装
  - 版本冲突时提示用户选择（如两个 Plugin 依赖同一个 MCP 的不同版本）

- **锁定文件**：`.zeek/plugin-lock.yaml` 记录当前安装的 Plugin 及其精确版本，确保团队成员 clone 项目后安装到相同版本

---

#### 🔲 C 层记忆（项目级知识图谱）

**功能含义**：在 B 层（结构化偏好/决策）之上，构建一个跨会话的实体关系图，让 Agent 理解项目中的实体（类、模块、API、数据库表、文件）及其关系，而不仅仅是离散的偏好条目。

**具体设计**：

- **实体类型**：
  - `Module`：Python 模块、JS 包、Rust crate
  - `Class`：类定义、接口
  - `Function`：函数/方法签名、参数、返回值
  - `APIRoute`：HTTP 端点、请求/响应格式
  - `DatabaseTable`：表名、字段、索引、关系
  - `Config`：环境变量、配置文件项
  - `Dependency`：外部依赖包及版本

- **关系类型**：
  - `IMPORTS`：模块 A 导入模块 B
  - `INHERITS`：类 B 继承类 A
  - `CALLS`：函数 A 调用函数 B
  - `REFERENCES`：API 端点引用数据库表
  - `DEPENDS_ON`：模块依赖外部包

- **构建方式**：
  - **静态分析**：首次打开项目时，扫描代码生成初始知识图谱（非 LLM，用 AST 解析）
  - **增量更新**：每次 Agent 修改文件后，自动更新受影响的实体和关系
  - **LLM 增强**：Agent 在对话中发现的隐性关系（如"这个中间件在所有 API 路由中都会执行"），通过 LLM 提取并补充到图谱中

- **注入策略**：
  - 当 Agent 需要修改某个文件时，自动注入相关实体的知识图谱子图
  - 例如：修改 `auth.py` 时，注入 `User` 类、`/login` 端点、`users` 表的 Schema 及其关系
  - 注入格式为紧凑的结构化文本，不占用大量 token

- **存储**：在 SQLite 中新增 `entities` 和 `relationships` 表，支持图查询

---

#### 🔲 子 Agent 递归调用（深度限制 2 层）

**功能含义**：V1 只能主 Agent → 子 Agent 一层委托。V2 支持子 Agent 在需要时调用其他子 Agent，形成二层委托链。

**具体设计**：

- **调用链示例**：`主 Agent → architect → researcher`（architect 在架构设计时调用 researcher 搜索技术方案）

- **深度限制**：硬限制 2 层，防止无限递归。`主 Agent(层0) → 子 Agent(层1) → 子 Agent(层2) → 禁止再委托`

- **循环检测**：如果一个子 Agent 试图调用已经在调用链中的子 Agent（如 `architect → researcher → architect`），直接拒绝并返回错误

- **权限继承**：子 Agent 的子调用继承该子 Agent 的权限，不能越权（如 architect 是只读的，它调用的 researcher 也只能是只读的）

- **上下文传递**：层 2 子 Agent 只接收层 1 子 Agent 给的任务描述，不感知层 0 主 Agent 的存在

- **用户可见**：子 Agent 执行卡片中显示调用链，如 `architect → researcher`，用户可逐层展开查看

---

#### 🔲 增量 Checkpoint 优化

**功能含义**：V1 使用 LangGraph 的全量 State 快照（每次 checkpoint 存储完整 State）。V2 优化为增量存储，只存储变化的部分。

**具体设计**：

- **增量策略**：每次 checkpoint 只存储当前 State 与上一个 checkpoint 的 diff，而非完整副本
- **存储格式**：`state_diff` 字段存储 JSON Patch（RFC 6902）格式的差异
- **恢复策略**：从最近的 checkpoint 开始，正向 apply 所有后续 diff，重建完整 State
- **保留策略**：保留最近 N 个全量 checkpoint（如每 10 个 checkpoint 存一个全量快照），中间增量 checkpoint 无限保留
- **收益**：对于长会话（100+ 轮对话），存储空间减少 80% 以上

---

#### 🔲 上下文压缩过程可视化

**功能含义**：让用户看到压缩前后的对比——哪些消息被压缩了、压缩成了什么摘要、压缩质量如何。

**具体设计**：

- **压缩日志**：每次压缩后生成一条日志，记录：
  - 压缩了哪些消息（消息 ID 范围）
  - 压缩前总 token 数
  - 压缩后 token 数
  - 压缩率（如 60%）
  - 生成的摘要内容

- **上下文面板新增视图**：
  - 时间轴视图：横轴是消息序号，纵轴是 token 占用，压缩点用折线标记
  - 压缩前后对比：点击压缩点，弹出侧面板，左边是原文，右边是摘要
  - 压缩质量评分：用户可对压缩质量打分（👍/👎），帮助改进压缩策略

- **配置调整**：用户看到压缩效果不好时，可以调整压缩策略参数（如摘要的详细程度、触发阈值）

---

#### 🔲 云端同步（会话 + 记忆）

**功能含义**：将本地 SQLite 中的会话历史、记忆数据、Agent 配置同步到云端，实现多设备无缝切换。

**具体设计**：

- **同步内容**：
  - 会话历史（`sessions` + `messages` 表）
  - B 层记忆（LangGraph Store 中的记忆条目，含元数据）
  - Agent 配置（`.zeek/agents/` 目录）
  - Skill 配置（`.zeek/skills/` 目录）
  - 批准记录（`approvals` 表）
  - 项目配置（`.zeek/config.yaml`、`mcp.json`）

- **不同步的内容**：
  - LangGraph checkpoint（运行时状态，仅本地）
  - Store 的向量索引（云端同步记忆条目后由各端本地重建）
  - 工作区文件（由 Git 管理）
  - API Key（仅本地加密存储，不同步）

- **同步策略**：
  - **增量同步**：每次会话结束后自动同步变更，而非全量上传
  - **冲突解决**：多设备同时修改时，采用"最后写入胜出" + 保留冲突副本
  - **离线优先**：断网时正常使用本地数据，恢复网络后自动同步

- **隐私控制**：
  - 默认关闭，用户主动开启
  - 可选择同步范围（仅会话 / 会话 + 记忆 / 全部）
  - 端到端加密（客户端加密后上传，服务器不可读）