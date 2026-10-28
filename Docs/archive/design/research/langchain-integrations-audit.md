---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# LangChain 集成能力核验：记忆、压缩、Skills 与 MCP

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回文档总索引](../../legacy-documentation-home.md)

> 核验日期：2026-09-05；产品状态同步：2026-09-06。状态：D01—D35 已决定，整组架构文档待最终确认；尚未获得代码实现授权，未进行本地依赖安装或运行验证。
> 范围：原始蓝图第 6—9、15 节；不修改原始蓝图，不包含 UI 实现。
> 总体架构见 [../architecture/architecture-design.md](../../history/design/architecture-design.md)，图执行能力见 [langgraph-capability-audit.md](langgraph-capability-audit.md)。

**当前决策覆盖早期候选建议**：用户已接受官方 beta API（D12），选用 `langchain.mcp.MCPAdapter`；明确不引入 `deepagents` 依赖（D13）。因此 Deep Agents 的 `SkillsMiddleware`、`FilesystemMiddleware`、`SubAgentMiddleware` 均已排除，也不拆包、复制其实现或借其他包绕过该约束。Skill 采用 LangChain 本体官方教程的渐进加载模式，用受控 `read_file` 激活并保留 `use_skill` 兼容入口；主/子 Agent 循环统一复用 `create_agent`。历史核验事实保留，但不再代表当前选型。
> 历史替代方案均明确标注为未选；后续 API 适配、字段和算法验证属于实现规格，不是待用户重新选择的产品事项。最新结论以 [../architecture/architecture-decisions.md](../decisions/original-decisions.md) 为准。

> 产品状态同步不表示重新核验全部外部来源。D28、D30、D31、D32 已接受建议；D29 明确将 Python/JS 自由代码工作流节点移至 V2。V1 保留其余五类工作流节点，以及 Shell 执行、Skill 脚本和 Plugin 依赖安装能力；代码节点延期不撤销这些既有执行能力。D28 的网络/MCP 边界、D30 的安全自动恢复、D31 的非交互 Shell/受控后台任务已定案；PTY 及 D32 涉及的 V2 实现细节留待 V2。D33 只采用系统钥匙环与环境变量，不采用口令解锁备选；D34 采用 Tavily 默认、Brave 可选；D35 接受 [技术栈文档](../architecture/technical-stack.md) 中辅助库组合，包括 Python 3.12、SQLAlchemy 2/Alembic 与受限 python-jsonlogic。

## 1. 核验方法与结论边界

本次同时使用用户指定的两个 MCP 服务：

- `docs-langchain`：通过 `search_docs_by_lang_chain` 搜索概念，通过 `query_docs_filesystem_docs_by_lang_chain` 读取官方文档正文。
- `reference-langchain`：通过 `search_api` 定位符号，通过 `get_symbol` 获取真实参数、行为说明和源码链接。
- 对参考索引缺失的 SQLite Store，追加查阅 LangChain 官方 GitHub 源码及其 PyPI 包；对 Skill 格式和客户端约定，查阅 Agent Skills 官方规范。

“参考索引未找到符号”不等于“框架没有能力”。特别是 `SqliteStore`：参考 MCP 的搜索没有命中，但官方说明、源码导出和发行包都存在证据。本文不会据此要求自建 SQLite Store。

本文的“已核验”表示文档或源码支持该结论；不表示已验证项目的 Python 版本、Windows 打包、依赖组合、数据库并发或服务器兼容性。依赖锁定和最小集成验证须在用户确认架构、允许实现后进行。

## 2. 需要修正的蓝图假设

| 蓝图位置 | 核验结果 | 架构处理建议 |
|---|---|---|
| 6.2 `store.put(..., metadata=...)` | `BaseStore.put` 没有独立的 `metadata` 参数 | 将置信度、来源和业务元数据放入 `value` |
| 6.3 无 embedding 时 `filter` 自动做关键词搜索 | `filter` 是结构化字段过滤，不提供一般全文关键词检索 | D22 已选 Store 事实源与可重建 SQLite 关键词索引 |
| 7.1 `keep` 等同于“近 20 轮” | 内置 `messages` 阈值按消息条数计数，工具消息也属于消息 | 定义用户轮次；不要将 20 条消息直接写成 20 轮对话 |
| 7.1 任意裁剪合法性由 `RemoveMessage` 保障 | 官方要求调用方确保裁剪后的 provider 消息序列合法 | 保持工具调用及结果成组，增加统一上下文组装约束 |
| 7.1 三层压缩和任意 pin 都是直接配置 | 内置摘要中间件没有三层年龄分区或 pin 参数 | 尽量采用内置摘要；额外策略作为明确的应用扩展，不叠加未经验证的多个裁剪器 |
| 8.3 Skill 激活完全不经过工具、框架自动知道模型决定 | LangChain 官方 Skills 教程通过工具渐进加载，Agent Skills 标准也允许文件读取 | 使用本体 `AgentMiddleware` 扩展点及受控读取；不引入 Deep Agents |
| 8.5 “后发现覆盖”但 `.agent/skills` 最后且最低优先级 | 同一规则内有矛盾 | 按 D25 已确认的唯一来源优先级实现 |
| 9.7 adapters 没有 `auth` 字段 | 当前旧适配器连接类型已有 `auth: httpx.Auth` | 不自行实现 OAuth 协议；交给现有客户端认证组件 |
| 9.7 `get_tools()` 返回工具后复用此前 stdio session | 官方明确每次调用建立新 session | 仅保留旧实现的历史说明；当前按已选 MCPAdapter 管理连接 |
| 9.7 adapters 是唯一官方路线 | LangChain 1.4.0 已加入 `langchain.mcp`，目前为 beta | D12 已接受 beta，当前采用 `MCPAdapter`；旧路线仅作历史参照 |
| 15.2 手写 `checkpoints` 表 | 表结构由实际 saver 版本拥有 | 应用只迁移业务表；不要照蓝图伪 Schema 创建框架表 |

## 3. SQLite Store 与长期记忆

### 3.1 已有官方实现及包归属

官方部署文档给出 `from langgraph.store.sqlite import AsyncSqliteStore`，并演示 `IndexConfig` 语义索引。该能力由 `langgraph-checkpoint-sqlite` 包提供，并非需要寻找一个名为 `langgraph-store-sqlite` 的独立包。[官方示例](https://docs.langchain.com/langsmith/custom-store)、[官方导出源码](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/langgraph/store/sqlite/__init__.py)

核验时 PyPI 公开发行版为 `langgraph-checkpoint-sqlite 3.1.1`，发布日期为 2026-07-30。官方仓库对应包配置声明 Python `>=3.10`，依赖 `langgraph-checkpoint>=4.1.0,<5.0.0`、`aiosqlite>=0.20`、`sqlite-vec>=0.1.6`。这些是版本证据，不是项目最终锁定清单。[PyPI 发行信息](https://pypi.org/project/langgraph-checkpoint-sqlite/)、[官方包配置](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/pyproject.toml)

FastAPI 的异步执行路径采用 `AsyncSqliteStore`，通过 `aput`、`aget`、`asearch`、`adelete` 访问。官方实现要求首次使用前运行 `await store.setup()`；连接由服务生命周期管理。[官方异步 Store 源码](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/langgraph/store/sqlite/aio.py)

官方部署指南提醒 SQLite 不适合生产部署。用户已确认本地单用户、单服务管理多项目，统一使用 `~/.zeek/zeek.db`；这是本地应用边界，不沿用云端多用户、高并发部署假设。仍需验证多运行写入竞争及备份恢复，不将异步 API 等同于多写者事务能力。[部署指南](https://docs.langchain.com/langsmith/custom-store)

### 3.2 真实 API 契约

参考 MCP 返回的同步公共接口如下；异步服务使用对应的 `a` 前缀方法：

```python
put(
    self,
    namespace: tuple[str, ...],
    key: str,
    value: dict[str, Any],
    index: Literal[False] | list[str] | None = None,
    *,
    ttl: float | None | NotProvided = NOT_PROVIDED,
) -> None

search(
    self,
    namespace_prefix: tuple[str, ...],
    /,
    *,
    query: str | None = None,
    filter: dict[str, Any] | None = None,
    limit: int = 10,
    offset: int = 0,
    refresh_ttl: bool | None = None,
) -> list[SearchItem]
```

来源：[BaseStore.put](https://reference.langchain.com/python/langgraph.store/base/BaseStore/put)、[BaseStore.search](https://reference.langchain.com/python/langgraph.store/base/BaseStore/search)。

业务记忆可采用以下值结构；元数据属于应用 JSON 文档，框架另外提供 item 的创建/更新时间：

```json
{
  "content": "Use PostgreSQL for the production database.",
  "category": "decision",
  "confidence": 0.95,
  "source_session_id": "session-id",
  "source_message_ids": ["message-id"],
  "status": "active",
  "pinned": false,
  "supersedes": null
}
```

建议只嵌入 `content` 等语义内容，通过 `IndexConfig.fields` 控制；状态、来源等用于结构化过滤。过期历史、知识替代、冲突处理、人工修改、提取队列仍是应用逻辑，Store 不自动决定哪条知识可信。

### 3.3 语义检索与无 embedding 降级

`query` 的自然语言检索依赖实现的 embedding 索引。`filter={"category": "decision", "status": "active"}` 是字段匹配。SQLite 当前源码的无向量分支按 `updated_at DESC` 排序；它不会把自然语言 `query` 转成全文关键词检索。`filter` 支持 JSON 值比较，也不等于 FTS。[BaseStore.search](https://reference.langchain.com/python/langgraph.store/base/BaseStore/search)、[SQLite 检索源码](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/langgraph/store/sqlite/base.py)

D22 已确定降级语义，以下保留已选方案与历史比较：

> 当前选择：D22 已接受下述第 2 项，要求中文/英文关键词检索；第 1 项仅保留为历史比较，不再作为待选功能替代。分词、短词及排序算法由实现规格确定，不重复提出产品问题。

1. **历史未选：仅结构化筛选**：未配置 embedding 时，只注入置顶记忆和按类别/状态过滤的近期记忆；不满足已确认的关键词检索体验，不作为当前方案。
2. **已选：保留关键词体验**：Store 仍是记忆事实源，应用维护可重建的 SQLite FTS 搜索投影，仅返回记忆 key，再经 Store 取值。索引更新、删除及重建需要应用负责。

不能为了避免自研而把字段等值匹配标注为“关键词搜索”。中文/英文关键词能力已确认，分词、短词搜索及排序细节由实现规格落实。

### 3.4 已确认语义与后续实现约束

- D18 已确认：自动提取默认关闭；启用后，在成功任务结束且无待处理用户输入时异步去重提取；关闭进程后保留队列继续处理，连续三次失败通知。
- 短会话未触发压缩时按需生成摘要作为提取输入，不能直接依赖压缩产物总是存在。
- D06 已确认统一用户数据库；用户/项目 namespace 保留业务隔离和跨项目用户记忆。
- D22 已确认“永不遗忘”禁止自动过期/清理，仍按相关性注入；手动删除会抑制旧来源重新提取。它不是每次强制注入全部固定记忆。
- 全量消息、Store 与 checkpoint 是不同写入接口，同一个 SQLite 文件并不自动让它们共享事务；需要明确恢复和补偿策略。

## 4. 上下文压缩与 pin

`SummarizationMiddleware` 已支持按 token、消息数或模型窗口比例触发，支持组合阈值；`keep` 支持保留消息数、token 数或比例。默认近 20 条消息不是近 20 个用户轮次。它会维护自己裁剪范围内 AI/Tool 消息对，摘要调用暂时失败时存在有限重试，失败最终仍可能上抛。[SummarizationMiddleware 参考](https://reference.langchain.com/python/langchain/agents/middleware/summarization/SummarizationMiddleware)

可以直接复用的内容包括：85% 比例触发、保留最近消息、摘要模型和提示词、token counter。蓝图的“20—50 轮摘要、50 轮以上结构化事实”、任意消息 pin、手动压缩预览不是现成参数，必须单独定义行为。

D17 已确认保留分层目标、token 预算优先，近期原文范围可缩短；pin 本身超限时明确暂停。复用框架摘要能力，由单一应用策略决定压缩区间、保留单元和长期事实提取，不让两个中间件独立删除同一份历史。

`RemoveMessage` 只是状态消息删除原语，需要 `add_messages` reducer。官方明确要求应用确保最终历史符合模型提供商限制，特别是工具调用与结果配对；它不会自动修复任意 pin 或任意裁剪造成的序列。[短期记忆与删除规则](https://docs.langchain.com/oss/python/langchain/short-term-memory#delete-messages)

pin 应以完整对话单元为基础，或转成单独的固定上下文片段；无法满足窗口预算时按已确认策略暂停。A 层原始消息保留完整正文，送模型的长工具结果使用截断视图并保留全文读取引用，避免仅留前 2000 字符后丢失可追溯内容。

上下文使用率应区分 provider 实际 usage 和调用前估算，不能将总 input token 数直接解释为每个来源的精确分区。State 可以记录“哪些内容被注入”，不能证明模型实际引用了哪条历史消息；后者只能由显式引用或引用标识支持。

## 5. 无 Deep Agents 的 Skill、文件、Shell 与子 Agent 路线

### 5.1 Skill 的官方模式与确需补充的薄层

复核两个 MCP 后，`SkillsMiddleware` 参考符号归属为 `deepagents`；LangChain 本体的官方 Skills 页面将“内置 Skills 支持”指向 Deep Agents，同时提供不依赖它的实施模式。因此不能将 `SkillsMiddleware` 写成可从 `langchain` 直接导入的现成组件。[历史符号归属](https://reference.langchain.com/python/deepagents/middleware/skills/SkillsMiddleware)、[LangChain Skills 模式](https://docs.langchain.com/oss/python/langchain/multi-agent/skills)

LangChain 官方完整教程仅要求 `langchain` 和所选模型适配器：定义轻量技能目录、`@tool load_skill`，用教程内定义的 `SkillMiddleware(AgentMiddleware)` 注入名称和说明，再交给 `create_agent` 完成调用。这里的单数 `SkillMiddleware` 是示例中自定义的类，不是发行包内置符号。教程还演示 `ToolRuntime`、`ToolMessage`、`Command(update=...)` 记录已加载技能。[官方 Skills 实施教程](https://docs.langchain.com/oss/python/langchain/multi-agent/skills-sql-assistant)

当前 Zeek 选择采用同一官方模式，并保留 D16 已确认的文件读取体验：

1. 应用资源注册层扫描配置来源、解析 `SKILL.md` frontmatter、校验目录和覆盖关系，生成当前 Run 的启用目录快照。
2. 通过 `create_agent(system_prompt=...)` 或本体 `AgentMiddleware` 的模型调用钩子添加 name、description、受控 location；不预注入全部正文。
3. 模型调用受权限控制的 `read_file` 读取 `SKILL.md`；`use_skill(name)` 是同一解析和读取入口的兼容封装，不创建另一套激活机制。
4. 读取结果提供正文、来源和资源基目录。需要记录激活状态时使用本体 `ToolRuntime` 与 `Command`；只有该版本正文仍在有效上下文中才跳过去重，压缩后可以重新加载。
5. 支持资源按需读、版本标识、启禁、导入、诊断和激活事件；Skill 指令或 `allowed-tools` 不产生权限提升。用户明确要求使用的 Skill 必须在任务执行前完成解析/加载，不能仅靠模型自发选择保证。

这里确需应用实现的是“目录/格式/来源/权限/激活记录”薄层，模型推理与工具循环继续由 `create_agent` 负责。无需复刻 Deep Agents backend 协议、默认工具体系或其技能实现。[AgentMiddleware 公共扩展点](https://reference.langchain.com/python/langchain/agents/middleware/types/AgentMiddleware)

Agent Skills 标准允许文件读取、专用激活工具或程序注入；不要求零工具激活。`.agents/skills/` 是跨客户端约定而非强制路径。保留项目级 `.agents/skills/`、旧 `.agent/skills/` 时应有唯一优先级；Plugin namespace 属发现身份，不改写 Skill 标准 name；蓝图第 15 节单个 `python-guide.md` 应改为目录 + `SKILL.md`。[Agent Skills 规范](https://agentskills.io/specification)、[客户端实施指南](https://agentskills.io/client-implementation/adding-skills-support)

### 5.2 组件归属与适用边界

| 能力 | 已核验组件及包 | 当前处理 |
|---|---|---|
| Skill 内置加载 | `deepagents.SkillsMiddleware` | 已排除；使用上节本体官方模式 |
| 全套文件读写/编辑/backend | `deepagents.FilesystemMiddleware` | 已排除，不拆包或复制 |
| Glob / Grep 搜索 | `langchain.agents.middleware.FilesystemFileSearchMiddleware` | D35 接受优先复用路线；仅搜索，不是文件读写中间件，适配兼容仍需验证 |
| 持久 Shell | `langchain.agents.middleware.ShellToolMiddleware` | 确属本体，但当前官方明确不支持 interrupt/HITL，不能直接承诺满足 Zeek |
| 本机 / Docker 执行策略 | 本体 `HostExecutionPolicy`、`DockerExecutionPolicy` | 可复用执行策略候选，仍需适配审批、运行记录和跨平台要求 |
| 文件读写/列表工具集 | `langchain_community.FileManagementToolkit` | 历史比较、当前未选；非本体，不加入既定依赖，不代表具备精确编辑/变更恢复 |
| 子 Agent 默认调度中间件 | `deepagents.SubAgentMiddleware` | 已排除；采用本体官方子 Agent 工具/子图模式 |
| 摘要与人工审批 | 本体 `SummarizationMiddleware`、`HumanInTheLoopMiddleware` | 继续复用；Zeek 权限策略和持久审批记录在应用层 |

包归属依据：[文件搜索](https://reference.langchain.com/python/langchain/agents/middleware/file_search/FilesystemFileSearchMiddleware)、[Shell](https://reference.langchain.com/python/langchain/agents/middleware/shell_tool/ShellToolMiddleware)、[Docker 策略](https://reference.langchain.com/python/langchain/agents/middleware/_execution/DockerExecutionPolicy)、[社区文件工具集](https://reference.langchain.com/python/langchain-community/agent_toolkits/file_management/toolkit/FileManagementToolkit)、[Deep Agents 文件中间件](https://reference.langchain.com/python/deepagents/middleware/filesystem/FilesystemMiddleware)、[Deep Agents 子 Agent 中间件](https://reference.langchain.com/python/deepagents/middleware/subagents/SubAgentMiddleware)、[本体 HITL](https://reference.langchain.com/python/langchain/agents/middleware/human_in_the_loop/HumanInTheLoopMiddleware)。

`FilesystemFileSearchMiddleware(root_path=..., use_ripgrep=True, max_file_size_mb=10)` 提供 Glob/Grep，rg 不可用时回退 Python。复用前仍需验证蓝图所需工具命名、gitignore、路径隔离、正则/输出协议及 vendored rg 路径；root 参数不是操作系统沙箱，也不替代对符号链接目标的权限检查。[文件搜索参考](https://reference.langchain.com/python/langchain/agents/middleware/file_search/FilesystemFileSearchMiddleware)

### 5.3 Shell 的关键限制与适配边界

官方内置中间件文档明确说明：持久 Shell 会话目前不能与 interrupt/HITL 一起工作。Zeek 需要高危逐次审批和崩溃恢复，因此不能直接在 `ShellToolMiddleware` 上叠加审批中间件后宣称具备该能力。其默认 shell 为 `/bin/bash`；配置中有 `shell_command` 也不代表已验证原生 PowerShell 兼容。[官方 Shell 限制](https://docs.langchain.com/oss/python/langchain/middleware/built-in#shell-tool)

当前建议是将“批准后执行的命令”作为独立操作：应用工具入口先产生审批及稳定操作 ID，恢复后执行一次受控命令并记录结果。执行部分优先验证本体 `DockerExecutionPolicy` 等现成策略的公开接口；若其生命周期仍受持久 Shell 约束，再使用标准进程/容器 API 实现薄执行适配，不重写 Agent 循环。容器重建后不会自动恢复 `cd`、环境变量、后台进程等 Shell 现场，必须显式记录可恢复状态或报告需重启操作。

`DockerExecutionPolicy` 默认关闭网络，可配置镜像、资源、只读根文件系统和用户；本机策略默认拥有完整宿主访问。组件不负责 Zeek 的网络白名单语义、操作批准指纹、工作副本版本、进程取消后副作用核对和完整输出产物。`read_file`/`write_file`/精确 `edit_file` 也需要经过统一执行入口：标准文件 I/O 可复用，路径校验、原子写、哈希校验、变更记录属于已确认产品要求的适配层。[Docker 策略参考](https://reference.langchain.com/python/langchain/agents/middleware/_execution/DockerExecutionPolicy)

### 5.4 子 Agent 复用本体工具与子图

`create_agent` 返回 `CompiledStateGraph`，已经包含模型→工具→模型循环，并接受 tools、middleware、checkpointer、store、context schema 和结构化输出；主 Agent 与五个子 Agent 均由它构造，外层 `StateGraph` 只编排阶段和工作流。[create_agent 公共接口](https://reference.langchain.com/python/langchain/agents/factory/create_agent)

LangChain 官方子 Agent 页面提供“每个 Agent 一个工具”及“单一分发工具”两种模式。Zeek 的 `delegate_task(agent_name, task, context_refs)` 可使用后一种：按注册表取 `create_agent` 图，将任务及必要引用作为独立输入，调用 `ainvoke` 并仅回传摘要/产物引用。角色过滤、`@agent` 强制委托、并发预算、取消传播、调用身份和文件写冲突处理是应用策略，无须引入另一个 supervisor 框架。[官方子 Agent 模式](https://docs.langchain.com/oss/python/langchain/multi-agent/subagents#single-dispatch-tool)

继承 checkpointer 的每次调用状态隔离模式支持 interrupt 和并行；跨调用延续上下文则是另一种显式模式，V1 不应无意共享子 Agent 历史。工具函数内部调用的子图不能被静态发现，`get_state(subgraphs=True)` 不会自动返回其内部状态；D15 已接受此边界。需要工作流内部断点的子图应由显式图节点调用；普通委托通过 Zeek 调用记录、公开流和上下文投影展示详情。[子 Agent 持久化与状态检查](https://docs.langchain.com/oss/python/langchain/multi-agent/subagents#checkpointing-and-state-inspection)

## 6. MCP：已选新路线与历史对照

### 6.1 已选路线：`langchain.mcp.MCPAdapter`

LangChain 2026-09-01 发布的 1.4.0 将 MCP 支持放入 `langchain.mcp`，依赖 `langchain[mcp]>=1.4.0`，建立在 FastMCP 上。官方明确将其列为 beta，API 可能变化。它替代 standalone `langchain-mcp-adapters` 的主要客户端入口。[发布说明](https://docs.langchain.com/oss/python/releases/changelog#sep-1-2026)、[迁移说明](https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters)

参考 MCP 确认入口为 `MCPAdapter(target)`，使用异步上下文和 `await adapter.list_tools(cache_mode="use")` 返回 LangChain 工具。目标可为 HTTP URL、显式本地路径、预建 FastMCP Client 等；普通字符串必须为 HTTP(S) URL，避免将配置字符串意外当作可执行本地脚本。[MCPAdapter](https://reference.langchain.com/python/langchain/mcp/adapter/MCPAdapter)、[list_tools](https://reference.langchain.com/python/langchain/mcp/adapter/MCPAdapter/list_tools)

这一新路线可以直接复用：

- FastMCP 传输处理、协议协商和连接管理。
- `MCPConfig` 兼容配置，或各服务器独立认证和协议协商的 `ClientGroup`。
- OAuth、Bearer 和自定义认证对象。
- MCP elicitation 映射为 LangGraph `interrupt()`，由 `Command(resume=...)` 恢复。
- 工具来源元数据、结构化结果和多模态内容转换。

蓝图需要混用本地、远程、新旧 MCP 服务器，集成设计按每个服务器独立 Client、应用注册表管理的边界组织。单一聚合 `MCPConfig` 会在协议时代协商上受最旧服务器影响；`ClientGroup` 可以各自协商。具体聚合方式属于实现规格，MCPAdapter 主路线已经确定。[连接文档](https://docs.langchain.com/oss/python/langchain/mcp/connections)

新工具在 discovery 上下文结束后仍可调用；默认每次调用进入并释放 client。若需要跨工具调用复用连接，应让 adapter 上下文包住相应 run。现代协议使用 sessionless 机制，不能将所有远程服务器都定义为必须维护 `Mcp-Session-Id`。[连接生命周期](https://docs.langchain.com/oss/python/langchain/mcp/connections#connection-lifecycle)

该路线不替应用决定懒启动、空闲超时、按会话隔离、工具启停、健康状态和审批策略。D12 已接受 beta；当前采用该路线，通过薄接口隔离 API、精确锁版本并进行针对性兼容验证。

### 6.2 历史对照：`langchain-mcp-adapters`（当前不选用）

以下保留早期审计事实，用于解释原始蓝图错误，不作为当前运行依赖。`get_tools(server_name=None)` 官方明确每个工具调用创建一个新 session；持久连接要显式使用 `client.session(server_name)` 并通过 `load_mcp_tools(session)` 绑定活跃 session，不能假设 discovery 自动持有会话。[get_tools](https://reference.langchain.com/python/langchain-mcp-adapters/client/MultiServerMCPClient/get_tools)、[session](https://reference.langchain.com/python/langchain-mcp-adapters/client/MultiServerMCPClient/session)

旧连接类型的 `StreamableHttpConnection` 已包含 `auth: httpx.Auth`、`headers`、`terminate_on_close` 等字段，标准 transport 值为 `streamable_http`。因此“只接受 headers、没有 auth 对应字段”不成立。自有 JSON 的 `auth` 仍需解析成客户端认证对象，但协议流程应复用现有库。[StreamableHttpConnection](https://reference.langchain.com/python/langchain-mcp-adapters/sessions/StreamableHttpConnection)

当前只实现 `MCPAdapter` 主运行路径，不同时维护旧适配器。若未来已选版本有阻塞问题，应报告验证结果后重新评估，不静默更换。

### 6.3 OAuth 与无 UI 服务边界

新路线的 FastMCP Client 可以接收 `auth="oauth"`，复用发现、动态客户端注册、浏览器授权及 token 交换；通过预建 `OAuth(..., token_storage=...)` 持久化凭据。默认内存存储不能满足蓝图的跨进程授权持久化。[认证文档](https://docs.langchain.com/oss/python/langchain/mcp/auth)

CoreService 应负责凭据存储适配、授权操作状态和回调接入。服务通过 API/SSE 告知客户端授权 URL，客户端负责展示或打开浏览器；回调验证和交换由服务及认证库完成。此处的授权 URL/回调桥接是服务集成任务，不是重新实现 OAuth。

本机访问边界已由 D01/D28 确定；回调 host/port 属架构实现规格。D33 已确认：`keyring` 使用系统钥匙环保存随机主密钥，`cryptography` 负责数据库内凭据密文；支持环境变量引用，不持久化其解析后的明文。系统钥匙环不可用时，诊断要求修复系统后端，或将支持静态凭据的连接改为环境变量引用。OAuth 持久 token 无法安全存取时保持不可用并报告原因，不把动态刷新凭据伪装为可写环境变量存储。已有密文不能因取密钥失败而生成新根密钥覆盖。

口令派生/口令包装主密钥方案是历史未选方案：V1 不提供主口令、口令解锁或 master-password API，也不自动降级到明文文件。该边界不改变客户端 API 无登录/无配对凭证的 D21 决定。固定 `authorization_url`/`token_url` 仅作为必要时的覆盖，不阻止标准自动发现，不提供弱化 PKCE 的产品选项。

### 6.4 Elicitation 与权限确认

新 adapter 原生支持服务端询问额外输入时暂停，并经 LangGraph interrupt 恢复；可与统一的待响应事项 API 共用通信机制，但事件应标明“工具请求补充输入”与“高风险操作审批”的不同目的。[迁移：Elicitation](https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters#elicitation)

MCP 的工具 annotations 是服务器声明，应用可用它帮助分类，但不应将“未声明 destructive”直接当作安全证明。工具启用许可、运行时参数级授权和凭据授权分别解决不同问题。

新路线不回答 sampling 或 roots 请求，官方说明此类调用会抛出 `NotImplementedError`。应在连接诊断中明确不支持的能力，不要宣称兼容全部历史 MCP 能力。[迁移：Sampling and roots](https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters#sampling-and-roots)

## 7. 存储及配置落地注意点

以下属于原始蓝图内部审阅结果，而非框架自动提供的功能：

- `messages_fts` 声明 `content='messages'` 和 `text_content`，但 `messages` 没有 `text_content` 字段；实际 Schema 必须提供可检索文本投影及同步方式。
- Checkpoint、Store 的内部表及迁移由各自适配器管理；应用表采用独立迁移版本，避免重建同名框架表。
- D06 已统一 `~/.zeek/zeek.db`；项目 `.zeek/` 继续承载可移植配置。全局会话索引、用户记忆与项目归属由业务模型及 namespace 共同表达。
- 环境变量解析遇到缺失变量应返回配置诊断，不应静默替换成空字符串后启动外部服务器。
- 蓝图说明省略 `type` 时按 `command`/`url` 推断，而伪代码直接默认 stdio；架构应统一推断规则并拒绝未知类型。
- 缓存的 MCP 工具目录与实际连接生命周期分开，首次列工具本身可能需要启动 stdio 进程；“第一次调用工具才启动”与“事先看到所有工具列表”需要缓存或预发现策略。

## 8. 实现前的最小验证清单

用户确认架构后，只围绕已选路线完成必要集成验证：

1. 锁定依赖后验证 Windows 上 `AsyncSqliteSaver` 与 `AsyncSqliteStore` 的初始化、异步访问、重启恢复及同库使用；embedding 关闭和开启各验证一条公开行为。
2. 对选择的检索降级策略验证实际返回结果，防止字段过滤误当关键词检索。
3. 通过本地 stdio 和远程 HTTP 示例验证发现、一次调用、复用/关闭、断连诊断及禁用工具。
4. 验证所选 OAuth 客户端的持久 token store 与服务回调接入；不重复编写 OAuth 协议算法测试。
5. 验证工具消息配对、已确认的分层/pin 策略及 Skill 受控读取；确认无 `deepagents` 直接或传递依赖，且不包含复制的 Deep Agents 实现。
6. 针对已选文件搜索组件验证蓝图要求的路径/忽略/输出行为；针对 Shell 的已知 HITL 缺口验证批准后单次执行、取消及重启恢复，不以“组件可导入”替代兼容性验证。
7. 验证 `create_agent` 子调用的独立上下文、并发结果、权限和公开事件；显式子图另验证已承诺的节点断点，不重复测试框架内部工具循环。

本轮仅产出设计审计文档，未编写实现代码，未运行测试或完整测试套件。
