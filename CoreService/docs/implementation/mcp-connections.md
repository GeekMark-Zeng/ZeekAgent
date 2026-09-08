# MCP 原生连接底座

[返回索引](../README.md) · [任务清单](task-list.md)

使用已经锁定的 `langchain.mcp.MCPAdapter`，不引入旧 adapters 或 Deep Agents。一个持有连接的任务负责进入和退出原生异步上下文，通过有界队列处理调用；不同调用任务可复用同一连接。队列和目录有数量/字节限制，关闭后不隐式重连。

取消在途调用会等待原生调用收束；关闭连接会取消当前调用并拒绝尚未派发的排队调用。建立连接期间关闭也会释放所有等待者。调用保留各自的 Python 上下文，因此可以在连接持有任务之外执行 LangGraph 中断和恢复。

已使用真实进程内 FastMCP 服务验证连接只建立一次、跨任务调用、取消不重派、目录限额、关闭与原生 elicitation。包含框架契约的 10 项测试通过，ruff/mypy（311 个源码文件）通过。

官方现代协议采用 `InputRequiredResult` 与按键返回的答案，直接交给原生 LangGraph `interrupt`/`Command(resume=...)`。进程内测试确认完整询问/恢复。旧式服务端主动推送的 elicitation 不能直接套用此机制；测试先遇到协议明确拒绝，再改用官方现代服务端输入模式。详见[官方 elicitation](https://docs.langchain.com/oss/python/langchain/mcp/tools#elicitation)和[连接生命周期](https://docs.langchain.com/oss/python/langchain/mcp/connections#connection-lifecycle)。

## 服务器配置管理

已接入服务器列表、创建、读取、修改、删除五个设计操作。配置位于用户数据目录 `mcp.json` 或项目 `.zeek/mcp.json`，使用 `mcpServers`；项目同名来源覆盖用户来源，删除项目覆盖后恢复用户定义。创建默认禁用，修改名称保持 ID，文件中显式保留 ID。配置操作只读写定义，不启动命令或连接远端。

旧 `type`、`streamable-http` 和根据 command/url 推断传输可读取，随后使用明确的 transport。旧 stdio 未声明执行模式时识别为待显式授权的本机配置，不因此启动进程。公共创建请求必须声明 stdio execution_mode。环境变量使用 `$VAR`/`${VAR}` 引用；认证头需环境引用，Bearer/OAuth 使用独立 Credential 引用。拒绝重复 JSON 键、传输歧义、内联认证头、非法 URL/头字段及关闭 PKCE。

全部修改复用持久配置写入、完整源文件摘要、资源版本和幂等响应；源写入后数据库发布失败可以重放。保留同一文件内其他服务器。无效的外部配置会阻止该来源解析并在 health 中报告 degraded，修复后恢复。

MCP 管理/格式/原生连接 28 项通过，后续配置及 Agent/Skill 联合验证 27 项通过、严格引用校验 20 项通过；三平台 mypy（316 源码文件）与 ruff 通过。运行时达到 103 个操作、78 条路径。

持久连接资源、首次授权、工具目录审批、HTTP/SSE/stdio 受控目标构造、OAuth 持久化、统一 Run 问题接口及实际 Agent 工具注册仍待接入；不能据此宣称 I19 或外部 MCP 联调完成。

## stdio 实际生命周期验证

真实 Windows Python stdio 服务复现了 keep_alive 传输在退出适配器后仍保留进程的问题：再次建立连接读取到了旧进程内计数。现由持有任务使用官方 Client.close 关闭底层传输，验证两次独立连接均启动新的进程状态。每个服务器独立持有，不接受 ClientGroup 聚合对象。

同时修复适配器构造失败时等待者未被释放的问题。9 项进程内/stdio 生命周期测试通过；这是本机真实 stdio 验证，不代表完整 MCP 授权、容器及其他平台联调已完成。

## 原生传输与实时凭据

增加显式 StdioTransport、StreamableHttpTransport 与 SSETransport 构造入口。构造前检查授权；HTTP 每次请求再次检查授权、请求来源和凭据。Bearer 通过 CredentialService 按用途/工作区解析，环境引用在请求时展开；撤销凭据后不再发送 HTTP 请求。禁止覆盖传输路由/协议头，不自动跟随重定向，不继承宿主代理环境。

本机 stdio 使用显式参数数组与环境引用，原生客户端保活由服务连接负责；未配置容器执行入口时，isolated 明确拒绝，不退回本机。OAuth 必须由后续受管授权流程提供，不采用 SDK 默认明文 token 文件作为替代。

目录读取复用 MCPAdapter 的客户端及官方 as_langchain_tool 转换函数，在一次发现中保留原始输出 Schema，不自建工具协议适配器。原生 HTTP 通过 FastMCP ASGI 协议栈验证，stdio 通过实际 Windows Python 子进程验证；传输、动态凭据和生命周期共 18 项通过，三平台 mypy（318 源码文件）通过。SSE 构造已接入，但其完整长连接联调、OAuth 和容器入口仍待后续。
