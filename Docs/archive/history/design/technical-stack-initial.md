---
status: historical
reviewed: 2026-10-13
---

# CoreService 初始技术栈与依赖选择

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> 状态：初始技术选型讨论与阶段基线（2026-09-09），按原文保留。Alembic、唯一 Docker 沙箱、候选搜索中间件及待确认措辞已被后续实现替代；当前依据见[现行技术栈](../../design/architecture/technical-stack.md)和[替代决策](../../design/decisions/current-decisions.md)。本次归档不表示重新运行原文所列验证。

[返回文档总索引](../../legacy-documentation-home.md)

> 更新日期：2026-09-09。状态：技术路线已进入实现；发行版本记录在 CoreService 的 pyproject.toml、uv.lock 和 requirements.lock.txt。
> 本文描述技术路线；实际验证和剩余交付范围见[实施记录](../core-service/implementation.md)与[任务清单](../core-service/implementation.md)。产品决定以 [architecture-decisions.md](../../design/decisions/original-decisions.md) 为准。

## 1. 已确认的框架路线

| 能力 | 选定路线 | 依据/约束 |
|---|---|---|
| 核心服务 | Python + FastAPI；REST/SSE；本机单用户统一进程 | C01、D01；D21 无客户端配对或登录 |
| 对话与工作流 | LangGraph StateGraph；内层 LangChain create_agent | D13；运行、子图、工具循环和恢复复用本体 |
| 事件 | 异步 v3 event stream + Zeek 稳定事件协议 | D12 接受 beta；框架事件与持久 SSE sequence 分离 |
| 模型 | LangChain 官方适配器 | D23；OpenAI Chat/Responses、Anthropic Messages 为 V1 必选；其他可选 |
| MCP | langchain.mcp.MCPAdapter、FastMCP；OAuth 复用底层 MCP SDK OAuthClientProvider | D12；beta 精确锁版；应用仅接入存储、请求边界和已有 FastAPI 回调，不另写 OAuth 协议 |
| 持久状态/记忆 | 官方 AsyncSqliteSaver / AsyncSqliteStore | D06 全局 SQLite；不手工创建框架内部表 |
| Skill | 本体 AgentMiddleware 和受控读取/兼容激活工具 | D13/D16；目录管理为薄应用层，不引入 Deep Agents |
| 沙箱 | 本机 Linux 容器；Docker 兼容引擎 | D03/D07/D28；V1 隔离 Shell/stdio MCP；D29 代码节点与其专用构建移 V2 |
| 交付 | wheel + uv，用户提供 Python/uv | D02；Windows x64、macOS x64/arm64、Linux x64 |

框架详细支持证据见 [LangGraph 核验](../../design/research/langgraph-capability-audit.md) 与 [LangChain 集成核验](../../design/research/langchain-integrations-audit.md)。`deepagents` 及其专属 Skills/Filesystem/SubAgent 中间件明确排除；最终依赖解析也要核对传递依赖。

D29 已将 Python/JS 工作流代码节点及专用运行时依赖构建移入 V2；V1 不需要为该节点打包 JS 运行时或维护代码节点镜像构建器。D26 Plugin 独立依赖环境和 D31 Shell/后台任务保持 V1 范围，二者不因节点迁移而删除。V1 条件节点仍需要受限表达式解释器。

## 2. 已选辅助库

以下组合由 D33–D35 确认，作为 V1 实现基线。锁定依赖已在当前 Windows 环境安装并分项验证；其他操作系统的完整运行验收继续由 I27 承接。

| 层 | 已选组件 | 用途与边界 |
|---|---|---|
| Python 基线 | Python 3.12 | 首个构建和 CI 验证基线；不凭文档推定更新解释器全部兼容 |
| ASGI | Uvicorn | 单服务进程运行；后台执行生命周期由应用管理 |
| 数据契约 | Pydantic 2 | HTTP/配置对象校验、schema 与错误定位 |
| 业务仓储 | SQLAlchemy 2 async + aiosqlite | 只管理应用表和短事务；框架 Saver/Store 保留自己的连接 |
| 迁移 | Alembic | 应用 schema 版本；框架迁移与业务迁移分开编排 |
| HTTP 客户端 | HTTPX | 外部 API、抓取、连接测试；统一超时/重定向与出口授权 |
| YAML | PyYAML 安全加载 | 不加载任意 Python 标签；版本化配置、Plugin、工作流文档 |
| JSON schema | jsonschema | 工作流动态输入/输出校验，与 Pydantic 的服务对象职责区分 |
| 工作流条件 | python-jsonlogic，受限操作符 profile | 复用解析/类型检查/求值；禁止任意宿主执行，资源限制由应用补充 |
| 凭据加密 | keyring + cryptography；环境变量引用 | 系统保存随机主密钥、DB 存密文；无可用钥匙环时修复系统设施或改环境引用，不做口令/明文备选 |
| 搜索 | langchain-tavily 默认；Brave 可选集成 | 独立搜索 API 凭据，费用不并入模型价格；无配置明确报告不可用 |
| 文件搜索 | 优先 FilesystemFileSearchMiddleware | 验证路径授权、gitignore 和 rg 分发；不引入 Deep Agents |
| 测试 | pytest、异步测试插件、HTTPX 测试客户端 | 按行为与受影响集合测试，遵守用户测试政策 |
| 静态检查 | ruff + mypy | 格式/lint 与静态类型检查，不维护两套同类工具 |
| 构建 | setuptools + uv lock/build | 原蓝图 rg 固定版本 vendoring 路线可沿用；wheel 不等于离线依赖全集 |

FastAPI 的 [lifespan](https://fastapi.tiangolo.com/advanced/events/) 可管理连接和后台资源，[原生 SSE](https://fastapi.tiangolo.com/tutorial/server-sent-events/) 从 0.135.0 提供编码与事件响应；业务迁移仍独立于 [SQLAlchemy SQLite 驱动](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html) 与官方 Saver/Store 的生命周期。uv 的 [锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/)用于固定实际解析结果。

## 3. 工作流条件解释器

D35 已选 `python-jsonlogic`，因为条件已是 YAML/JSON 中的数据，库提供操作符注册、JSON Schema 类型检查和求值接口。它的语义不完全等于 jsonlogic.com，不宣称与任意 JavaScript JSONLogic 实现完全兼容。[项目文档](https://jsonlogic.readthedocs.io/latest/)、[操作符与使用说明](https://jsonlogic.readthedocs.io/latest/usage/index.html)

Zeek 应定义版本化 profile，初期仅包含必要的布尔、比较和只读字段访问。规则大小、深度、字符串/集合输入规模需设上限；结果必须为 boolean。库的存在不代表自动提供可抢占或硬 CPU 预算，超出静态可约束范围的表达式不得放在服务主事件循环求值。[求值 API](https://jsonlogic.readthedocs.io/latest/api/evaluation.html)

CEL 是已比较但未选的路线。`cloud-custodian/cel-python` 与发行名为 `cel-expr-python` 的另一项目不同，不能混为同一 Python 包。本方案只采用已选 JSONLogic profile，不引入第二套解释器。[cel-python 官方仓库](https://github.com/cloud-custodian/cel-python)、[cel-expr-python 官方仓库](https://github.com/cel-expr/cel-python)

## 4. 网页搜索

D34 已选 Tavily 的独立集成 `langchain-tavily.TavilySearch` 为默认，Brave 作为可配置替代。两者都有现成 LangChain 工具接入，不需要通过子 Agent MCP 访问，也不会突破 V1 子 Agent 禁止 MCP 的规则。[Tavily 集成](https://reference.langchain.com/python/langchain-tavily/tavily_search/TavilySearch)、[Brave 集成](https://reference.langchain.com/python/langchain-community/tools/brave_search/tool/BraveSearch)

实施时 Tavily 复用上述原生工具及其 `api_wrapper` 扩展点，将传输替换为有界、可取消、逐目标授权的 HTTPX/HTTPCore。Brave 使用官方搜索 API 的薄异步适配以复用同一传输边界，无需为单个同步工具引入 langchain-community 依赖组；功能选择与 D34 一致。具体验证见[网络工具](../core-service/features/web-tools.md)。

搜索 API key 独立于模型 key。服务记录搜索调用量与可得的计费信息，不硬编码套餐价格，也不承诺免费额度无凭据或无限可用。未配置任何搜索服务时，`web_search` 返回配置诊断，不编造搜索结果；`web_fetch` 是否可用仍按 URL 网络权限独立判断。[Tavily API credits](https://docs.tavily.com/documentation/api-credits)、[Brave Search API](https://brave.com/search/api/)

## 5. 凭据加密与 API 访问分离

D21 已决定本机 API 无配对凭证。这不取消蓝图中的 Provider API key 和 OAuth token 本地加密要求。

D33 已确定 `keyring` 保存随机主密钥，SQLite `zeek_credentials` 保存带版本的密文与密钥引用；另一种受支持来源是环境变量。keyring 支持 Windows、macOS 和 Linux 系统后端；Linux Secret Service/KWallet 需要实际可用的服务，不能认为安装 Python 包后一定可用。[keyring 后端与 headless 条件](https://keyring.readthedocs.io/en/latest/)

使用 `cryptography` 的 Fernet/MultiFernet 认证加密和轮换原语。密文 payload 包含凭据 ID、scope、schema version 与实际秘密，解密后检查身份匹配；外层记录格式版本和 key ID。主密钥仅在系统钥匙环与服务内存中使用，不进入 DB、checkpoint 或配置导出。[Fernet 与轮换](https://cryptography.io/en/latest/fernet/)

没有可用系统钥匙环时，返回 `system_keyring_unavailable`，用户可修复系统设施或将该配置改成环境引用；不提供应用主口令、KDF 包装或口令解锁接口。环境变量缺失返回 `env_missing`，只保存变量名，不持久化其实际值。依赖不可用凭据的任务保留状态，凭据可用后才继续。

已有密文但主密钥不可读时给出不可用诊断，不新建主密钥覆盖旧记录；不自动切到明文或不安全的替代后端。数据库备份不包含系统主密钥：在原钥匙环可访问的环境可恢复凭据，其他环境需恢复系统设施或重新配置凭据；会话与其他非秘密数据仍可还原。

## 6. 不采用的重复实现

- 不另写模型/工具 Agent 循环，使用 create_agent。
- 不另写图调度、checkpoint 序列化、interrupt 或 OAuth 协议。
- 不引入 Deep Agents，也不复制其实现来绕过依赖约束。
- 不把教程中的自定义 SkillMiddleware 命名为“内置可导入组件”；只实现满足 Zeek 目录/管理需求的薄策略。
- 不直接将 ShellToolMiddleware 作为 run_shell：官方当前 persistent shell 不兼容 interrupt/HITL。审批边界、命令执行与可恢复结果记录须分开；可复用执行策略需验证公开接口，而非私有耦合。
- 不把 SQLite Store filter 当全文搜索，不把 Graph checkpoint 当文件系统快照，不把单文件 DB 当跨组件自动事务。

## 7. 锁版与验证门槛

官方文档证明功能存在，依赖最终版本由支持 API 的最低需求和实际包解析联合确定。已核验新 MCP 路线需要 `langchain[mcp]>=1.4.0`，部分图运行控制依赖 `langgraph>=1.2`，SQLite Store 在 `langgraph-checkpoint-sqlite`；这些是能力下限和包归属，尚不是完整可安装锁表。

设计批准后先完成最小兼容验证：四个平台的依赖可安装性、异步 Saver/Store 同库初始化与恢复、v3 外/内图事件、MCP 两种传输与 OAuth、搜索配置和受限条件求值。仅在候选不满足已确认要求时调整；涉及产品取舍的变化重新提问，纯补丁版本修订记录原因。

技术栈选择已闭合，整组设计定稿候选待用户最终确认；本轮未安装包、未运行原型或测试。

当前 OAuth 授权使用同一 FastMCP/MCP SDK 的原生握手，API 只负责宿主回调和加密存储；显式端点在无发现元数据时作为预注册客户端的回退。实现验证与实际发行边界见 [OAuth 接入记录](../core-service/features/mcp-connections.md#oauth-授权回调与运行刷新i19h)。
