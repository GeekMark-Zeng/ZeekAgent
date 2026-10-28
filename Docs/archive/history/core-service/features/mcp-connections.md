---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# MCP 原生连接底座

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

2026-09-14 I26g4d 更新：隔离 MCP 可写挂载在接受和启动前都必须满足活动 Run 的全部冻结权限上限与实时权限；放宽当前设置不扩大旧 Run。原来可能错误接受的连接现在返回 403，已批准但未启动的 Job 也会复核。边界与测试见[配置恢复验收](configuration-continuation.md)，兼容性影响见[变更记录](../../../reference/api/breaking-changes.md)。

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

## 持久连接、后台审批与目录确认

迁移 0025 增加会话/服务器唯一连接和版本化工具目录。五个连接/目录操作已经接入：列表、创建、关闭连接，以及读取目录、启禁工具。连接响应附带启动 `job_id`；同一服务器和会话的并发客户端复用资源与任务。初始 Job 请求审批，批准后才进行网络/进程启动和目录发现；关闭待审连接会取消 Job 并作废审批。

启动前做上下文/来源与凭据预检，确定未执行的错误保留 Operation 为 not_started。进入启动后结果无法确认时，Operation/Job 进入核对流程并阻止新连接绕过。核对已成功的历史启动只回填 disconnected，不重复启动；仅核对未执行者可以通过原 Job 显式恢复。尚未进入启动的领取中断可恢复排队。连接资源保留实际协商的协议版本，服务停止/重启不会假装继承原客户端句柄。

发现的工具默认未确认、未启用；首次启用需要当前目录摘要。目录发生变化时撤销旧确认，新增工具保持禁用。删除服务器前必须关闭或核对关联连接；通过 API 禁用服务器或改变连接参数会关闭关联连接。关闭在审批交接期间发生时，版本检查阻止原工作线程重新启动它。

API/后台自动执行、MCP/Job 审批、迁移/备份与任务调度 32 项通过；后续三个核对/预检场景通过，后台自动执行场景也单独通过。原生连接/API/传输组合 26 项通过，严格配置 22 项通过。ruff、三平台 mypy（323 源码文件）、源码行数、wheel/sdist 构建及 OpenAPI 两种形式校验通过。运行时现为 108 操作、81 路径；设计 rc.24 为 146 操作、109 路径、293 模型。

后续继续：Agent/工作流实际 MCP 工具派发与询问桥接、OAuth、隔离 stdio、SSE 长连接、外部配置实时监听及异常关闭/硬崩溃下的完整资源核对。这些未完成能力不由管理接口或进程内测试替代。

## 主 Agent 工具与持久询问（I19f）

版本 18 起 Run 冻结已启用且已确认目录的 MCP 工具、输入/输出 Schema 和服务器定义。模型看到稳定的 `mcp_tool_...` 函数 ID，描述包含 `mcp:<server_id>/<tool_name>`；Agent 的 tools 可以填写稳定 ID、完整名称、`mcp:<server_id>/*` 或 `mcp:*`。内置 Build 包含 MCP 选择器；I26g2 按已确认的 Plan 边界修复了错误的只读 MCP 例外，Plan 不注册或执行 MCP，包括用户覆盖及继承 Plan 的工作流节点。V1 子 Agent 不注册 MCP。

每次实际协议请求前复核冻结与当前 Agent、用户/工作区工具上限、当前目录启禁/摘要、服务器连接定义、会话执行上下文和审批。当前采用逐调用明确审批；不会从目录确认推导任意参数均获准。尚未连接的服务返回明确依赖错误，按需连接仍由后续子项承接。

复用官方 MCPAdapter/as_langchain_tool 转换、原生内容和 interrupt。官方 Adapter 在回答恢复时从第一轮重发，因此通过原生 Client 的公开 session 接口包裹协议调用，逐次保存请求摘要、结果产物与 Operation；再次经过已确认轮次时读取持久产物，未确认结果必须先核对。网络响应丢失不会盲目补发。请求次数每次工具调用最多 100 轮，以限制异常循环。

原生 mcp_elicitation 中断在图检查点确认后映射成 RunQuestion，保持官方原始中断 ID，不在工具内部新增第二个中断。客户端读取 `/runs/{id}/questions` 或 RunSnapshot；问题 input_schema 的 `x-zeek-mcp-resume-schema` 指明 JSON 回答格式。仍通过现有 inputs API 提交一个文本内容块，例如：

```json
{"responses":{"label":{"action":"accept","content":{"value":"amber"}}}}
```

也可返回 decline 或 cancel；URL 模式仅确认动作，不伪造表单值。服务严格检查请求键、动作和表单字段，拒绝重复 JSON 键、非有限数字及外部 Schema 下载。每个表单的本地引用在自身 Schema 内解析。有效回答映射回官方 resume 结构；多个待答中断须全部解决后才续跑。

最终原生 ToolMessage 保存为不可变 `mcp-result.json`，历史只存预览和引用；跨轮及固定摘要来源恢复时读取完整内容，保留结构化产物和多模态内容。模型能力及上下文容量继续在实际派发前检查。

验证：MCP/询问/审批/Skill 联合 56 项通过；MCP 跨轮/上下文/Agent 联合 44 项通过；表单本地引用先复现失败再修复。ruff、Windows/Linux/macOS 的 mypy（329 源码文件）、1500 行限制及离线 wheel/sdist 构建通过。本批使用受影响集合，没有重复完整套件。真实外部账户、SSE 长连接、OAuth、隔离 stdio、懒连接/目录通知和硬崩溃跨模块验收继续实施。

官方核验：[MCP 工具转换](https://reference.langchain.com/python/langchain/mcp/tools/as_langchain_tool)、[原生 elicitation](https://docs.langchain.com/oss/python/langchain/mcp/tools#elicitation)。

检查点恢复补充：若原生中断已持久化但业务问题尚未写入，启动恢复会在检查点身份及未知效果检查后，重建同一稳定问题并恢复 waiting_input；不会重新请求远端。原生 MCP/执行恢复的 18 项组合测试通过。

## OAuth 原生存储接入

迁移 0026 将 OAuth 客户端注册信息与令牌引用绑定到服务器 ID 和连接配置摘要。实现 MCP SDK 的 TokenStorage 接口，所有客户端密钥、access/refresh token 都复用现有系统钥匙环加密 CredentialService；数据库中的绑定表只保留引用。令牌刷新使用同一 Credential ID 的版本化更新，撤销与刷新竞争时撤销不会被覆盖，环境变量引用不由服务改写。

存储使用绝对到期时间；重新读取时转换为剩余寿命，过期值不会变成新的完整有效期。先复现底层 OAuthClientProvider 初始化没有重建 token_expiry_time 的行为，再由原生 Provider 构造入口补齐公开 context 的到期状态；验证过期令牌首先产生 refresh_token 请求，未携带旧令牌调用 MCP。

本节是 OAuth 凭据及原生适配底座，尚不代表授权 URL、浏览器回调或运行时自动刷新已接入服务。原生存储/凭据/升级首次验证 17 通过、1 到期适配失败；修复后 5 项 OAuth 存储验证通过，4 项凭据刷新/撤销验证通过。

## OAuth 授权、回调与运行刷新（I19h）

迁移 0027 和三个 API 已接入。创建事务后，服务持有原生 MCP 临时连接，使用真实协议握手触发 OAuth，因此不假设目标接受普通 GET 探测。底层 MCP SDK 负责发现、动态客户端注册、PKCE S256、state/issuer 校验、授权码交换及刷新；应用管理存储、生命周期、目标校验和回调。临时连接结束后释放，执行用连接仍走原有会话连接与目录审批。

回调 URL 按服务器稳定，避免预注册客户端每次修改重定向地址；事务 ID 和 state 每次独立。客户端从创建响应取得 callback_url，通过 GET 读取准备好的 authorization_url，再自行打开浏览器。回调可使用事务 ID 或稳定别名，但必须匹配准确的未消费 state。拒绝、过期、重复参数、重复回调、缺失或冲突的 code/error 均有明确结果；可选 iss 交给原生库检查。重启不会重发授权码，未完成事务标记失败并要求新事务。

存在标准元数据时，显式 authorization_url/token_url 约束发现结果；没有元数据的预注册客户端可使用显式端点回退。安全参数仍由原生库生成，配置不能覆盖 state/PKCE 等参数或把密钥放进端点 URL。OAuth 请求不自动重定向，不降级 HTTPS；元数据/令牌响应有大小上限，持久 SSE 资源流不使用累计字节上限代替 MCP 消息边界。

令牌和注册密钥继续保存在加密 Credential 中。每次运行请求重读当前凭据，按服务器串行刷新，防止多个连接同时消费同一 refresh token；已撤销引用不会被刷新复活。显式环境令牌可在无钥匙环时使用，但互动授权需要系统钥匙环，不能降级为明文。MCP 服务器 authorization_status 是当前本地凭据/授权等待状态，不代表之后的每个远端请求都会成功。

用户配置示例（重启后生效）：

```yaml
settings:
  oauth:
    authorization_ttl_seconds: 600
    pending_authorizations: 20
```

同一服务器只允许一个待完成事务。仅修改服务器名称不取消授权，禁用或改变连接定义会取消；删除服务器前须先解决待完成授权。已接受回调后的交换由服务持有，客户端断开不会触发自动重发。

验证记录：OAuth/存储/传输/升级组合 32 项、OAuth/连接/主 Agent 组合 32 项通过；原生握手及全部 OAuth API 最新 15 项通过，环境令牌/加密存储等 7 项和响应边界 2 项通过。真实外部账户、其他操作系统和完整 legacy SSE 仍待交付验收，不由原生库加本地协议服务的验证替代。

依据：[LangChain MCP OAuth](https://docs.langchain.com/oss/python/langchain/mcp/auth#oauth-authentication)。直接使用锁定的 MCP SDK 2.1.1 原生协议实现，保持与所选 MCPAdapter/FastMCP 一致，不引入第二套 OAuth 库。

## legacy SSE 真实网络验证（I19i）

使用服务持有的回环 TCP 监听器和原生 FastMCP SSE 服务，验证同一 GET 事件流跨多次调用复用、请求头传递到 GET/POST、取消通知到达服务端且无需重新连接、关闭后流和监听任务释放。另通过真实 SSE 网络完成显式端点 OAuth/PKCE，检查原生 verifier/challenge、单次令牌交换和临时授权连接释放。

`mcp-sse-complete.log` 三项通过。这是当前 Windows 的真实回环网络测试，补充此前的 SSE 构造验证；外部部署、实际账户与其他操作系统仍由最终交付验收承接。没有新增或替代 MCP 协议实现。

## 工具目录通知（I19j）

旧协议通过 FastMCP MessageHandler 接收 tools/list_changed；2026-07-28 协议在服务器声明对应能力时，通过原生 MCP SDK subscriptions/listen 订阅。收到通知后由持有连接的任务刷新目录，不在协议接收回调中执行阻塞操作。新协议未声明通知能力的服务器不发起订阅。

通知合并处理，目录数量和字节限制继续适用。目录摘要不变时不重复发布；改变时先更新数据库并清除旧目录批准，再替换内存工具，连接版本与状态事件同步更新。客户端重新读取目录并针对新摘要启用工具。旧 Run 的冻结目录不自动切换到新定义；排队的旧调用即使队列已满，也会在执行前拒绝。已派发操作保留其真实结果，不因通知重复执行。

订阅结束、刷新或目录保存失败时关闭连接，保存可读诊断并要求重新连接。没有自动重放订阅或工具请求。47 项相关定向测试及三平台静态类型检查通过；真实外部服务器与多操作系统验收另行记录。

## 按需会话连接（I19k）

已有获批工具目录时，版本 21 的首次工具调用会自动申请当前会话的连接；已断开或失败的连接可按新调用重新申请。服务器目录尚未发现/批准时不向模型暴露工具，仍使用连接 API 完成首次发现。

连接创建沿用现有 Job、启动审批、幂等与同会话合并。连接未就绪时工具返回错误状态及连接/Job 标识，客户端可查询 Job 并处理启动审批；服务不会伪造工具结果，也不在模型回合中忙等用户批准。启动完成后再次调用，工具本身的逐次审批继续生效。运行中的原生协议请求不自动重连，未知结果仍必须核对。

接受前验证工具参数、实时权限和冻结服务器目标；连接接受事务再次核对目标与当前版本，避免在模型提出调用后悄悄换地址。隔离会话不会自动改为受信任宿主 MCP；此类例外仍需显式连接上下文。

37 项相关定向测试及三平台静态检查通过。此处完成的是按需连接申请与现有审批流程的衔接，容器 MCP 及整体交付验收继续实施。

## 未知调用的结果核对（I26g3）

成功核对先验证最终 ToolMessage 或协议轮次的原生 JSON 产物，再结束 unknown 状态。结果附件独立保留；读取与恢复使用相同类型校验，格式错误或已知归属不符可修正后重提。最终结果直接复用，协议轮次在原生适配器中复用；elicitation 恢复为持久问题，答复只发送后续轮次。详情和 result 示例见[操作核对](operations.md#mcp-回执与恢复i26g3)。

当前 LangChain 适配器仅支持 elicitation 输入请求；SDK 可表示的 sampling、roots 和仅 request_state 的继续轮次并不等于适配器支持执行，这些结果不能通过成功核对。字段名和别名兼容由原生 SDK 解析，没有替换 MCPAdapter 或新增协议循环。已通过 docs-langchain/reference-langchain 及锁定包源码核对 [as_langchain_tool](https://reference.langchain.com/python/langchain/mcp/tools/as_langchain_tool) 和 [elicitation](https://docs.langchain.com/oss/python/langchain/mcp/tools#elicitation)。
