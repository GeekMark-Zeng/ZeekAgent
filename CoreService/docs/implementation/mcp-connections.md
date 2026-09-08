# MCP 原生连接底座

[返回索引](../README.md) · [任务清单](task-list.md)

使用已经锁定的 `langchain.mcp.MCPAdapter`，不引入旧 adapters 或 Deep Agents。一个持有连接的任务负责进入和退出原生异步上下文，通过有界队列处理调用；不同调用任务可复用同一连接。队列和目录有数量/字节限制，关闭后不隐式重连。

取消在途调用会等待原生调用收束；关闭连接会取消当前调用并拒绝尚未派发的排队调用。建立连接期间关闭也会释放所有等待者。调用保留各自的 Python 上下文，因此可以在连接持有任务之外执行 LangGraph 中断和恢复。

已使用真实进程内 FastMCP 服务验证连接只建立一次、跨任务调用、取消不重派、目录限额、关闭与原生 elicitation。包含框架契约的 10 项测试通过，ruff/mypy（311 个源码文件）通过。

官方现代协议采用 `InputRequiredResult` 与按键返回的答案，直接交给原生 LangGraph `interrupt`/`Command(resume=...)`。进程内测试确认完整询问/恢复。旧式服务端主动推送的 elicitation 不能直接套用此机制；测试先遇到协议明确拒绝，再改用官方现代服务端输入模式。详见[官方 elicitation](https://docs.langchain.com/oss/python/langchain/mcp/tools#elicitation)和[连接生命周期](https://docs.langchain.com/oss/python/langchain/mcp/connections#connection-lifecycle)。

这是内部连接底座。服务器配置管理、持久连接资源、首次授权、工具目录审批、HTTP/SSE/stdio 受控目标构造、OAuth 持久化、统一 Run 问题接口及实际 Agent 工具注册仍待接入；不能据此宣称 I19 或外部 MCP 联调完成。
