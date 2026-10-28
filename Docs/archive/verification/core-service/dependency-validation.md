---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 依赖锁定与兼容性验证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回文档总索引](../../legacy-documentation-home.md) · [实施记录](../../history/core-service/implementation.md)

## 2026-10-08 · 框架补丁升级与应用适配

| 组件 | 原版本 | 当前锁定版本 |
|---|---|---|
| LangChain | 1.4.0 | 1.4.3 |
| langchain-core | 1.6.2 | 1.6.7 |
| LangGraph | 1.2.11 | 1.2.14 |
| langgraph-sdk | 0.4.4 | 0.4.6 |
| langchain-openai | 1.6.0 | 1.6.7 |
| langchain-anthropic | 1.7.1 | 1.7.5 |

仅定向更新上述六个包，`pyproject.toml`、`uv.lock` 和发行用 `requirements.lock.txt` 同步。Python 3.12、OpenAI/Anthropic 底层 SDK、SQLite 检查点包及其他依赖继续使用原固定版本；当前锁中共 144 个包记录。各供应商独立 SDK 环境保留自己经过核验的完整锁，不强制继承主服务的新版本。

采用更新的具体原因与适配：

- [LangGraph 1.2.13](https://github.com/langchain-ai/langgraph/releases/tag/1.2.13) 修复并行任务完成后仍显示已回答中断，以及历史检查点分支更新的问题。使用包含这些修复的 1.2.14，继续按中断 ID 恢复；不把执行失败的任务与已经完成的任务混为一谈。
- [LangChain 1.4.3](https://github.com/langchain-ai/langchain/releases/tag/langchain%3D%3D1.4.3) 会为历史中的无效工具调用补充错误 `ToolMessage`。同轮有效/无效调用混合时，服务将框架生成的错误结果写入原有消息协议，保留调用 ID、原始参数、错误状态与上下文来源。该记录属于模型尝试，不虚构工具执行或文件副作用；后续对话可恢复完整调用组。
- [原生中断回答格式](https://github.com/langchain-ai/langgraph/pull/8886) 接入工作流审批、节点失败处理与循环暂停。`Interrupt.response_schema` 与现有业务回答格式保持一致；JSON Schema 字典仅描述格式，答案仍经 CoreService 原有验证与审批边界校验。

服务继续使用原生 `create_agent`、v3 流和官方 SQLite Saver/Store。未引入 Deep Agents、额外执行次数限制或新的公共 HTTP/SSE 字段；StudioClient 仍通过稳定的服务契约通信。

验证汇总：216 个不同后端场景通过。原生模型协议与思考设置先完成 26 项；随后受影响集合收集 194 项，首次 167 通过、17 失败、10 项独立 SDK 环境未配置而跳过。14 个失败项在正常宿主文件权限下定向复测通过；另外 3 项仍使用旧副本夹具，改为显式采用生产的 WorkspaceFileService、读取原工作区最新内容并验证取消等待后通过。配置既有 ChatDeepSeek 隔离测试环境后，10 项 worker/HTTP/消息适配测试通过。计数扣除了两批共有的 4 项框架契约，不把失败复测重复计数；未执行全量服务套件。

并行中断用例在 1.2.11 上先失败，在 1.2.14 上通过；另外保留旧版创建的真实 SQLite 检查点，用新版恢复剩余任务，已完成节点没有重复执行。工具历史回归确认错误结果可进入下一轮上下文，且不会创建额外工具尝试或重复记录。工作流原生回答格式的三个场景先失败，适配后通过。

567 个源码模块 Mypy、受影响文件 Ruff/格式、锁文件与安装依赖一致性检查通过。Windows 内置服务已重建，包内六项版本逐一核对，4 项真实 Sidecar 打包测试通过；客户端契约生成仍为 154 个操作、316 个模型、65 个请求验证器，仅文档来源摘要更新。桌面编译和 NSIS 安装包已生成，产物摘要见 StudioClient 的交付记录。受限环境不能创建 Python 版本链接及解压 NSIS 工具缓存，构建使用正常宿主权限完成。

本轮不调用真实付费模型，不修改用户会话数据库；其他操作系统及真实供应商账号仍需要独立验收。原有 v3 流、MCP beta 警告继续保留。

## I01 · 2026-09-06

实际环境：Windows x64，项目内安装的 CPython 3.12.14。Python 与 uv 的本机辅助文件位于被忽略的 `.tools/`，包环境为 `.venv/`，没有修改系统 PATH 或要求使用全局 Python 3.14。

| 组件 | 实际锁定版本 |
|---|---|
| LangChain / langchain-core | 1.4.0 / 1.6.2 |
| LangGraph | 1.2.11 |
| langgraph-checkpoint / sqlite 包 | 4.2.0 / 3.1.1 |
| FastAPI / Uvicorn | 0.141.1 / 0.52.4 |
| Pydantic / SQLAlchemy / Alembic | 2.13.5 / 2.0.52 / 1.19.2 |
| FastMCP / MCP | 4.0.3 / 2.1.1 |
| langchain-openai / langchain-anthropic | 1.6.0 / 1.7.1 |
| langchain-tavily / python-jsonlogic | 0.2.18 / 0.2.0 |
| aiosqlite / sqlite-vec | 0.22.1 / 0.1.9 |

完整依赖以 [uv.lock](../../../../CoreService/uv.lock) 为准；解析得到 145 个包记录，含可选依赖及平台条件。已检查锁中不含 `deepagents`。锁文件为 uv 生成的数据，不手工裁剪或拆分；源代码继续遵守单文件 1,500 行限制。

通过 `docs-langchain` 和 `reference-langchain` 核对了 [v3 事件流](https://docs.langchain.com/oss/python/langgraph/event-streaming) 与 [新 MCPAdapter](https://reference.langchain.com/python/langchain/mcp/adapter/MCPAdapter)，随后以已安装包的公开接口完成以下可重复测试：

| 验证行为 | 结果 |
|---|---|
| 外层 StateGraph、内层 create_agent、异步 v3 消息与子图 namespace | 通过；图异步流结果使用 `await stream.output()` |
| AsyncSqliteSaver 与 AsyncSqliteStore 同库、关闭连接后读回 | 通过；消息 checkpoint 与 namespace 中的事实均保留 |
| 原生 interrupt、关闭连接、Command 恢复 | 通过；恢复后消息符合预期并到达结束节点 |
| FastMCP 进程内服务 → MCPAdapter 工具发现与调用 | 通过；工具真实返回计算结果 |
| JSONLogic 独立注册表允许比较/变量、拒绝未注册操作符 | 通过 |

执行 `pytest tests/compatibility -q`：4 个测试通过。模型使用确定性测试适配器，没有向外部模型服务发送请求。v3 和新 MCPAdapter 会发出预期的 beta 警告，保留该事实，不将它们描述为稳定 API。

`ruff check`、`ruff format`、`mypy`、`uv lock --check` 和 `uv build` 通过；已检查 wheel 包含实际 Python 包及类型标记。构建工具提示项目内缓存可能进入分发包，已检查本次构建产物文件清单，缓存与辅助运行环境未进入包。

未完成的验证：macOS/Linux 实际安装和运行、stdio/HTTP/legacy SSE、OAuth/PKCE、真实 Provider、容器与出口限制、embedding、业务数据库迁移和并发故障恢复。上述事项分别由后续任务承接，不能从本次兼容测试推定已通过。

## I07b · 2026-09-06

将已在锁中的 OpenAI 3.8.0、Anthropic 1.4.0 和 HTTPX2 2.12.0 显式固定为直接依赖，便于追踪原生 SDK 适配；应用 HTTP 客户端继续使用 HTTPX 0.28.1。两个原生 SDK 在本次锁定版本使用 HTTPX2，不能注入 HTTPX 0.28 客户端。锁共 146 个包，包含此前增加的 filelock，无 Deep Agents。

通过 docs-langchain 与 reference-langchain 核对 [原生模型重试](https://docs.langchain.com/oss/python/langchain/middleware/built-in#model-retry)、[ModelRetryMiddleware](https://reference.langchain.com/python/langchain/agents/middleware/model_retry/ModelRetryMiddleware) 及 [ChatOpenAI](https://reference.langchain.com/python/langchain-openai/chat_models/base/ChatOpenAI) 后，以安装包和协议流测试确认实际签名。三次 retry 是首次请求之后的三次；关闭 SDK 重试，避免层间倍增。

三协议的 10 个本地模拟响应场景覆盖文本/用量、环境凭据隔离、撤销、瞬时限流重试和权限拒绝不重试。Anthropic 客户端所有权及起始用量兼容集中在薄子类中，有专项回归；未手写替代消息解析器。没有访问真实供应商服务。

## I06b 后台执行 · 2026-09-06

将已锁定的 LangSmith 0.12.2 列为直接依赖，用官方 `tracing_context(enabled=False)` 明确关闭主运行的外部 tracing。锁仍为 146 个包；本机业务事件和执行用量继续持久化。

## I07f 备用模型 · 2026-09-06

通过 docs-langchain 与 reference-langchain 核对 [ModelFallbackMiddleware](https://reference.langchain.com/python/langchain/agents/middleware/model_fallback/ModelFallbackMiddleware) 及[原生说明](https://docs.langchain.com/oss/python/langchain/middleware/built-in#model-fallback)，再读取当前安装版本的异步实现。原生组件负责顺序替换模型及跨协议缓存标记处理，但没有错误谓词参数；服务在传给它的 handler 入口阻止非模型错误继续派发，并检查实际图片/工具/输出能力。没有复制原生回退循环，也没有引入 Deep Agents。


## I09b 工作副本 · 2026-09-07

将既有锁中的 pathspec 1.1.1 提升为直接运行依赖，复用 GitIgnoreSpec 解析非 Git 目录的作用域忽略规则；锁仍为 146 包。Windows 原生 Git 2.55.0.windows.3 验证 detached/no-checkout、read-tree、dirty 文件、unborn/子目录回退、linked worktree、子模块/LFS/稀疏拒绝；未验证其他宿主平台或容器。图状态继续由 LangGraph Saver 管理，不引入 Deep Agents 或替代 Saver。

## I10f/I11c 网络与容器 · 2026-09-08

Tavily 固定 0.2.18，增加直接 HTTPCore 依赖，Brave 改为使用同一受控传输的异步薄适配，移除仅由 Brave 可选依赖引入的 langchain-community/classic/text-splitters、NumPy 和 httpx-sse。随后新增 sandbox 可选依赖 Docker SDK 7.2.0，当前锁共 142 包。依赖在安装阶段下载，容器镜像须由显式安装命令下载并固定实际 image ID，核心 wheel 不内嵌两者。

两个 LangChain MCP 确认原生 ShellToolMiddleware 暂不支持人工中断，因此复用 create_agent/interrupt 并为本服务进程协议接入 Docker SDK。实际 SDK create 请求序列化、模拟容器输出/清理和原生 Agent 路由已验证；本机没有容器引擎，真实外部容器测试明确跳过，不作为跨平台运行证据。
