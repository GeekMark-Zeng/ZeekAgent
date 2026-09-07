# 依赖锁定与兼容性验证

[返回文档总索引](../README.md) · [实施记录](progress.md)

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

完整依赖以 [uv.lock](../../uv.lock) 为准；解析得到 145 个包记录，含可选依赖及平台条件。已检查锁中不含 `deepagents`。锁文件为 uv 生成的数据，不手工裁剪或拆分；源代码继续遵守单文件 1,500 行限制。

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
