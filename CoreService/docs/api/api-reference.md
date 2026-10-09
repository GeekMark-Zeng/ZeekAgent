# ZeekAgent CoreService V1 API 参考

rc.76：新增 `getWorkspaceAvailability` 与 `reassociateWorkspace`。目录失效保留历史并拒绝新执行；关联须携带版本与幂等键，所有会话继续保留原工作区归属。见[目录状态与关联](../implementation/workspace-availability.md)。

rc.75：会话创建、读取与 PATCH 支持 reasoning_effort，null 恢复模型默认，已接受 Run 保留冻结参数；见[会话模型设置](../implementation/session-model-settings.md)。

rc.73：新会话直接读写工作区，changeset apply仅用于历史文件恢复；分叉file_snapshot_ref必须为null。详见[兼容性说明](breaking-changes.md)。

[返回文档总索引](../README.md)

> 接口规范版本：1.0.0-rc.76；日期：2026-10-09。状态：V1 设计与实施契约；验收范围见实施记录，运行时另行导出 OpenAPI。
> 本文依据已确认的 D01–D74 和运行/存储契约展开；不代表业务实现或端到端验收已完成。

本规范定义 **156 个操作、116 个路径、318 个数据模型**。OpenAPI 采用 3.1.0，以便使用 JSON Schema 2020-12 的联合类型和条件约束，并兼顾工具兼容性。

rc.71 修正意图分类默认输出预算为 4096，保留显式配置、模型上限和已接受 Run 的冻结值；没有新增字段或操作。默认值与恢复边界见[兼容性记录](breaking-changes.md)。

rc.62 新增 BedrockOptions、ProviderDefinition.bedrock 与 bedrock_converse 协议；151 操作/113 路径不变，308 Schema。区域和基础模型提示参与冻结与激活，严格客户端需升级，见[兼容性记录](breaking-changes.md)。

rc.61 新增 VertexOptions、ProviderDefinition.vertex 和 google_vertex/anthropic_vertex 协议；151 操作/113 路径不变，307 Schema。项目/区域参与冻结与激活，严格客户端需升级，见[兼容性记录](breaking-changes.md)。

rc.60 新增 kinetica_sql 协议与原生 SQLAssist 生成接入；151 操作/113 路径/306 Schema 不变。严格枚举客户端应升级，参见[兼容性记录](breaking-changes.md)。

rc.59 新增 runpod_jobs 协议与原生队列接入；151 操作/113 路径/306 Schema 不变。Profile.name 指定部署 endpoint ID，严格枚举客户端应升级，见[兼容性记录](breaking-changes.md)。

rc.58 新增 contextual_generate 协议，接通 Contextual Generate；151 操作/113 路径/306 Schema 不变。严格枚举客户端应更新类型，模型发现返回明确不支持，参见[兼容性记录](breaking-changes.md)。

rc.57 新增 AbsoOptions 与 ProviderDefinition.abso，要求明确双模型路由；151 操作/113 路径不变，306 Schema。旧配置可省略新字段，严格客户端使用新类型前更新生成代码，见[兼容性记录](breaking-changes.md)。

rc.56 新增 CloudflareOptions 与 ProviderDefinition.cloudflare；Cloudflare 账号参与激活和运行冻结，使用新类型的严格客户端须升级。151 操作/113 路径不变，305 Schema；见 [Cloudflare 接入](../implementation/cloudflare-sdk.md) 和 [兼容性记录](breaking-changes.md)。

rc.55 新增 cohere_chat 协议并接通原生 Cohere V2；151 操作/113 路径/304 Schema 不变。严格枚举客户端须更新类型，包括只读目录响应；思考开关、工具/图片与发现边界见 [Cohere 接入](../implementation/cohere-sdk.md) 和 [兼容性记录](breaking-changes.md)。

rc.54 新增 ShroudOptions 与 ProviderDefinition 可选 shroud 字段，1Claw 使用 Agent API Key 专用认证；旧配置可省略，路径和协议枚举保持原样。严格客户端类型升级及前置条件见 [Shroud 接入](../implementation/shroud-provider.md) 和 [兼容性记录](breaking-changes.md)。

- [OpenAPI 主入口](openapi/openapi.yaml)：可维护的 YAML，引用按模块拆分的路径与模型。
- [OpenAPI 单文件](openapi/openapi.json)：所有规范引用已内聚，可直接导入支持 OpenAPI 3.1 的工具。
- [完整字段与请求/响应模型](api-models.md)：字段类型、必需性、默认值和联合/条件约束。
- [SSE 事件参考](api-events.md)：逐类事件、载荷及断线补发规则。
- [验证记录](openapi/validation-report.md)：本次实际执行的规范、引用、示例和负例检查。
- 设计依据：[架构](../architecture/architecture-design.md)、[决策](../architecture/architecture-decisions.md)、[运行契约](../architecture/api-runtime-contract.md)、[存储与工作流](../architecture/storage-workflow-contract.md)。

D47 明确覆盖工作区文件操作：已授予 workspace_full 时，边界内文件读写、批量/递归删除不触发额外高危确认；权限配置文件的内容修改同样适用，但不自动改变强制权限或激活外部目标。真实越界目标及工作副本审核合入按各自既定规则处理。

## 1. 范围与接入

统一前缀 `/api/v1`。示例地址 `http://127.0.0.1:8765` 中的端口仅用于文档，客户端应使用实际配置的本机监听端口。

V1 不使用客户端登录、API Bearer token 或配对凭证；OpenAPI 全局 `security: []`。服务仍仅监听回环地址并校验 Host 和浏览器 Origin，CORS 不使用任意来源通配。Provider/MCP/GitHub 凭据属于服务访问外部系统的凭据，不是本机 API 的认证方案。

V1 输入为文本和图片；导入包作为不执行的文件传输。工作流支持 `agent`、`branch`、`approval`、`mcp_tool`、`subgraph`，明确拒绝 `code`。不提供 PTY/stdin、口令解锁、市场或云同步 API。工具执行通过 Agent/工作流和权限入口驱动，不新增绕过审批的任意 Shell REST 入口。

启用执行器时，capabilities.workflow_node_types 返回上述五类节点；禁用执行器时为空。这里报告服务实现的节点类型，具体模型、MCP 连接与权限是否满足仍在运行前校验。

本次补全了现有行为必需的读回和恢复入口：单消息/单授权/安装计划/工作流版本读取、显式模型发现、OAuth 回调和未知副作用的证据核对。它们用于闭合既有能力，不增加新的 Agent 功能。YAML 中的旧字段 `type` 等只在配置导入边界映射；公共工作流 MCP 类型统一为 `mcp_tool`。

## 2. 请求、版本与幂等

普通请求使用 `Content-Type: application/json`，上传使用 `multipart/form-data`。字段采用英文 `snake_case`，时间为 UTC RFC 3339，ID 与游标均不透明。不得把资源 ID 当成本地路径。

| 请求头 | 规则 |
|---|---|
| `If-Match` | 修改版本化资源时必填，格式如 `"3"`，与资源响应 `ETag` 一致；缺失 428，过期 412 |
| `Idempotency-Key` | 产生执行或持久副作用的 POST 必填；客户端为一次逻辑动作生成并在重试中复用 |
| `Last-Event-ID` | SSE 重连游标；非空时优先于查询参数 `after`，所选游标无效时拒绝请求，不回退 |
| `Range` | 产物下载支持一个字节区间，如 `bytes=0-1023`；不支持的区间返回 416 |

幂等键唯一域为 `(method, normalized_path, key)`，另存请求体和影响语义的请求头哈希；同键同输入返回原结果，同键异输入返回 409。校验类 POST 不要求幂等键。命令入口也遵循被映射操作的并发和权限规则，不是绕过路径。

正文中的 `expected_version` 通常与对应资源 ETag 相同。审批例外：正文检查 `Approval.request_version`，If-Match 检查资源 `version`，二者分别比较，不能把版本变化后的旧批准套到新操作。Context/Pin/Breakpoint 操作分别比较自己的版本，不能直接使用父 Session 的版本。

请求对象拒绝未声明字段；工具参数、元数据、JSON Schema 与工作流输入等明确声明的动态对象除外。PATCH 顶层省略表示不变，nullable 字段的 null 表示清空，列表整体替换。若传入完整 `definition`，它替换该来源的整份定义；需要继承时先读取当前定义并按配置规则生成完整新定义。

GET 是读取；唯一协议例外是携带已校验单次 state 的 OAuth 回调。模型列表 GET 只读缓存/声明，远程刷新使用显式 POST。

## 3. 返回、分页与错误

同步创建返回 201；异步执行返回 202、稳定 Run/Job/Process ID 和 `Location`；同步删除返回 204 无正文。202 仅表示已接受，完成结果通过资源 GET、Job.result 或 SSE 查询。HTTP 断开不取消任务。

所有 HTTP 响应包含服务生成的 `X-Request-ID`；错误正文的 request_id 与之相同，运行时 OpenAPI 也声明该头。获准 Origin 的浏览器可读取 ETag、Location、X-Request-ID、Retry-After、Content-Disposition、Content-Range、Accept-Ranges 和 Allow。Expose-Headers 仅使实际返回的头可见，不意味着每个响应都带齐这些头。

列表使用 `limit`（默认 50，最大 200）、`cursor`、`snapshot_cursor`，返回 `items,next_cursor,snapshot_cursor`。游标绑定过滤和排序；快照失效返回 410。每个具体操作的额外过滤参数列在下方。

统一错误形状：

```json
{"error":{"code":"version_conflict","message":"The resource version changed.","retryable":false,"request_id":"req_01","details":{"expected_version":3,"current_version":4}}}
```

| HTTP | 主要语义 |
|---|---|
| 400 | 请求组合或游标参数不合法 |
| 403 | 本机/Origin/Host/工具权限拒绝；与外部 Provider 认证错误区分 |
| 404 | 资源不存在 |
| 405 | 路径存在但方法不支持；统一错误正文保留路由器提供的 Allow 响应头 |
| 409 | 会话占用、审批已决定、代次冲突、合入冲突、幂等冲突或未知副作用尚未核对 |
| 410 | 事件/快照/预览/checkpoint 已过期；不得静默替换锚点 |
| 412 / 428 | 资源版本冲突 / 缺少版本前置条件 |
| 413 / 415 / 416 | 内容过大 / MIME 不支持 / 下载 Range 不合法 |
| 422 | 字段、工作流类型或业务 schema 不合法，含 `node_type_not_supported` |
| 429 / 503 | 资源容量不足 / 依赖不可用；可附 `Retry-After` |
| 500 | 未预期服务错误，返回关联 request ID |

模型/工具异步失败通常写入 Run/Job/Attempt，而不是把已经返回的 202 改成错误 HTTP 响应。SSE 头发出之前可以返回普通错误；发出之后不能在流中混入一个“HTTP 错误 JSON 响应”，应记录事件或关闭连接供重连。

## 4. 客户端调用流程

1. 读取 `/health`、`/capabilities`；注册工作区或创建 `workspace_id:null` 的纯聊天会话。
2. 配置 Provider 及系统钥匙环/环境凭据，必要时显式探测和测试；取得有效模型 ID。
3. POST 会话 `/turns`，带幂等键；取得 Run ID，GET Run/SSE 观察执行。
4. 审批事件出现时 GET Approval，核对操作摘要；提交对应版本和 digest 的决定。只有第一个有效决定生效。
5. 引导用 Run `/inputs`，明确取消用 `/cancel`，普通新消息用 `/turns` 排队，三者不能混为一项操作。
6. 获取 change set，按文件/整批接受，再 apply；合入不是 commit/push 授权。
7. 重连先用原 SSE 游标；收到 410 时获取业务快照并从快照游标之后续订。实际增量去重见事件文档。

请求示例（标准 shell 写法；Windows 使用 `curl.exe` 时可将 JSON 放入文件并使用 `--data-binary @request.json`）：

```bash
curl -X POST http://127.0.0.1:8765/api/v1/sessions/session_01/turns \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: turn-request-01' \
  --data '{"input":{"content_blocks":[{"type":"text","text":"Review this module."}],"mentioned_agents":["code-reviewer"]},"mode":"plan","busy_action":"queue"}'
```

```json
{"turn_id":"turn_01","run_id":"run_01","status":"queued","generation":1,"version":1,"links":{"run":"/api/v1/runs/run_01","events":"/api/v1/events?run_id=run_01"}}
```

```bash
curl -N 'http://127.0.0.1:8765/api/v1/events?run_id=run_01'
```

## 5. 重要语义边界

- 一个会话可以有多个排队 Run，但只能有一个任务持执行槽；等待审批、暂停和恢复核对期间仍持槽。
- 消息分叉重建新上下文/工作副本，不复制运行中的工具、审批或子图现场。原线 checkpoint 恢复与消息分叉是不同操作。
- 高危批准仅绑定同一 operation ID；普通 grant 可按范围复用并可撤销。批准不保证执行成功，取消也不撤销远端写入。
- 未知操作只有提交证据并核对后才能继续；“确认未执行”不自动重新执行，仍需显式恢复及权限检查。
- Gist 默认公开，先预览、后显式发布同一 digest；预览本身不外发。凭据从不出现在响应、事件或日志中。
- V1 没有主口令解锁接口；系统钥匙环不可用时修复设施或改环境引用。删除 env 凭据只删除引用，不删除宿主变量。
- 工作流条件使用受限 JSONLogic；图步进以 super-step 为边界，代码节点拒绝。正文 YAML 的语义由服务另行校验，OpenAPI 不能直接解析 YAML 字符串中的节点。
- OpenAPI 声明 shape/类型约束；授权匹配、循环/引用语义、状态转换、CAS、并发和副作用一致性仍需服务实现并验收，不能仅靠 schema 自动保证。

## 6. 操作目录

目录中的路径表省略统一前缀；每个操作详情给出完整路径。JSON 示例是 schema 示例，资源 ID、模型、凭据和文件应替换为服务实际返回的值，不能直接据此假定资源存在。

### 内置命令参数

`commands/execute` 是类型化操作的便捷入口，`args` 不能包含任意命令或 Shell。下列参数在 OpenAPI 的条件 schema 中已有约束。

| name | args | 会话与版本要求 |
|---|---|---|
| plan / build | `{}` | 必需 session_id、expected_version；下一轮切换 |
| model | `{"model_ref":"provider/model"}` | 必需 session_id、expected_version |
| tree | `{}` | 必需 session_id |
| fork | `{}` 或指定 message_id | 必需 session_id；返回分叉预览，不直接重放工具 |
| export | format、include_subagent_details、include_artifacts、include_images 均可选 | 必需 session_id；返回导出任务 |
| clear | `{}` | 必需 session_id、有效 Context 的 expected_version；保留历史 |
| help | `{}` 或 command | 不要求会话 |
| agents / skills / mcp / permissions | `{}` | 可提供 session_id，省略时查询用户级范围 |

## 服务与配置

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/health` | [getHealth](#gethealth) |
| `GET` | `/capabilities` | [getCapabilities](#getcapabilities) |
| `GET` | `/service/settings` | [getServiceSettings](#getservicesettings) |
| `PATCH` | `/service/settings` | [patchServiceSettings](#patchservicesettings) |

### `getHealth`

`GET /api/v1/health` — 读取服务健康状态

读取服务健康状态。

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Health](api-models.md#health) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getCapabilities`

`GET /api/v1/capabilities` — 读取协议与执行能力

读取协议与执行能力。

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Capabilities](api-models.md#capabilities) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getServiceSettings`

`GET /api/v1/service/settings` — 读取有效服务设置

读取有效服务设置。

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ServiceSettings](api-models.md#servicesettings) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchServiceSettings`

`PATCH /api/v1/service/settings` — 更新服务设置

permissions 支持 automatic_level、max_level、allowed_tools 的部分更新；allowed_tools 为 null 表示取消本层工具名单限制，空列表表示本层不允许任何工具。修改复用版本及幂等检查，收紧在下一次工具派发前生效，已有 Run 的冻结上限保留，详见[权限设置](../implementation/settings.md)。

更新服务设置。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 同一逻辑修改使用同一键；相同键配合不同语义输入返回 409。 |

**请求正文**：`application/json` → [SettingsPatch](api-models.md#settingspatch)

```json
{"limits":{"tool_timeout_seconds":120}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ServiceSettings](api-models.md#servicesettings) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 工作区

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/workspaces` | [listWorkspaces](#listworkspaces) |
| `POST` | `/workspaces` | [createWorkspace](#createworkspace) |
| `GET` | `/workspaces/{workspace_id}` | [getWorkspace](#getworkspace) |
| `PATCH` | `/workspaces/{workspace_id}` | [patchWorkspace](#patchworkspace) |
| `DELETE` | `/workspaces/{workspace_id}` | [deleteWorkspace](#deleteworkspace) |
| `GET` | `/workspaces/{workspace_id}/configuration` | [getWorkspaceConfiguration](#getworkspaceconfiguration) |
| `PATCH` | `/workspaces/{workspace_id}/configuration` | [patchWorkspaceConfiguration](#patchworkspaceconfiguration) |
| `POST` | `/workspaces/{workspace_id}/imports` | [importWorkspace](#importworkspace) |
| `POST` | `/workspaces/{workspace_id}/exports` | [exportWorkspace](#exportworkspace) |

### `listWorkspaces`

新增可选查询 archived（布尔）和 deleted（布尔，默认 false）。deleted=true 返回维护用删除记录；默认不包含这些记录。

`GET /api/v1/workspaces` — 列出已注册工作区

列出已注册工作区。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [WorkspacePage](api-models.md#workspacepage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createWorkspace`

`POST /api/v1/workspaces` — 注册工作区

注册已有本机目录，不初始化 Git，也不修改项目文件。不同路径经规范化指向已注册目录时，返回冲突及已有工作区 ID。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [WorkspaceCreate](api-models.md#workspacecreate)

```json
{"root_path":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Workspace](api-models.md#workspace) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getWorkspace`

`GET /api/v1/workspaces/{workspace_id}` — 读取工作区

读取工作区。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | 路径 | 是 | [Id](api-models.md#id) | 工作区 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Workspace](api-models.md#workspace) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchWorkspace`

请求可包含 name、archived 中的一个或两个字段；不接受空对象或显式 null。archived=true 归档，false 恢复；归档后阻止新会话、分叉和新 Run，已接受运行继续。

`PATCH /api/v1/workspaces/{workspace_id}` — 更新工作区元数据

更新工作区元数据。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | 路径 | 是 | [Id](api-models.md#id) | 工作区 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [WorkspacePatch](api-models.md#workspacepatch)

```json
{"name":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Workspace](api-models.md#workspace) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getWorkspaceConfiguration`

`GET /api/v1/workspaces/{workspace_id}/configuration` — 读取解析后的工作区配置

读取解析后的工作区配置。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | 路径 | 是 | [Id](api-models.md#id) | 工作区 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [EffectiveConfiguration](api-models.md#effectiveconfiguration) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchWorkspaceConfiguration`

`PATCH /api/v1/workspaces/{workspace_id}/configuration` — 更新工作区配置

permissions 只修改项目层，不能覆盖用户层硬限制；effective.permission_layers 分别返回 user/workspace，执行时取各层交集。项目的 full 或 null 不扩大用户层权限。

写入工作区配置层。省略字段按继承规则处理；可空字段可用 null 清空，列表整体替换。授权撤销立即生效。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | 路径 | 是 | [Id](api-models.md#id) | 工作区 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 同一逻辑修改使用同一键；相同键配合不同语义输入返回 409。 |

**请求正文**：`application/json` → [WorkspaceConfigurationPatch](api-models.md#workspaceconfigurationpatch)

```json
{"default_agent":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [EffectiveConfiguration](api-models.md#effectiveconfiguration) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `importWorkspace`

`POST /api/v1/workspaces/{workspace_id}/imports` — 导入可迁移的工作区数据

导入冻结的 zeek.workspace/1 资料包，以新 ID 重建历史；声明默认禁用，目标依赖需重新绑定。配置冲突不覆盖原值，声明支持拒绝或重命名。分步持久化并支持重启复用，历史和 Job 完成共同提交；已完成的声明/记忆步骤可先可见。原 Operation 保存在保留源包中，不迁移可执行 checkpoint、凭据或审批授权。详见[迁移与恢复](../implementation/workspace-transfer.md)。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | 路径 | 是 | [Id](api-models.md#id) | 工作区 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [WorkspaceImport](api-models.md#workspaceimport)

```json
{"source_ref":{"kind":"local","path":"example"},"selection":["configuration"],"conflict_policy":"reject"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `exportWorkspace`

`POST /api/v1/workspaces/{workspace_id}/exports` — 导出可迁移的工作区数据

导出所选业务数据和配置，不包含凭据、提供方密钥值或检查点内部数据。工作副本原始文件仅在被选为产物时导出。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | 路径 | 是 | [Id](api-models.md#id) | 工作区 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [WorkspaceExport](api-models.md#workspaceexport)

```json
{"selection":["configuration"]}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 会话与分叉

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/sessions` | [listSessions](#listsessions) |
| `POST` | `/sessions` | [createSessionFromMessage](#createsessionfrommessage) |
| `GET` | `/sessions/{session_id}` | [getSession](#getsession) |
| `GET` | `/sessions/{session_id}/title-job` | [getSessionTitleJob](#getsessiontitlejob) |
| `PATCH` | `/sessions/{session_id}` | [patchSession](#patchsession) |
| `DELETE` | `/sessions/{session_id}` | [deleteSession](#deletesession) |
| `GET` | `/sessions/{session_id}/tree` | [getSessionTree](#getsessiontree) |
| `POST` | `/sessions/{session_id}/fork-previews` | [previewFork](#previewfork) |
| `POST` | `/sessions/{session_id}/forks` | [createFork](#createfork) |
| `GET` | `/sessions/{session_id}/checkpoints` | [listCheckpoints](#listcheckpoints) |

### `listSessions`

新增可选查询 deleted（布尔，默认 false）；deleted=true 可获取已删除会话的最新版本及清理 Job，用于后续物理清理或查询。

`GET /api/v1/sessions` — 列出会话

列出会话。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |
| `archived` | 查询参数 | 否 | 布尔值 | 按归档状态筛选。 |
| `parent_session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按父会话 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [SessionPage](api-models.md#sessionpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createSessionFromMessage`

`POST /api/v1/sessions` — 通过首条消息创建会话并立即接受执行

请求必须包含首条 input，不接受 title，不支持空会话。服务在一个事务中保存 Session、原始首条消息、Turn、queued Run、工作副本准备 Job（如需要）和 session_title Job，**不等待任何标题模型调用**，立即返回 201 SessionStarted。客户端直接使用 run.run_id 读取快照或订阅 SSE，不能再重复提交首条消息。

session.title 首先是首条文本的单行摘要（最多 80 字符）；仅图片/附件时使用临时说明。title_job_id 是持久标题任务 ID。为了避免并发额度为 1 时标题抢在首轮前，标题 Job 等首轮结束、暂停或等待人工输入/审批后才领取；排队等待不占 Job worker 或模型额度。正式标题继续使用 LangChain 原生结构化调用及首轮冻结的模型配置，执行超时 60 秒，失败只影响 Job，不撤销会话、不失败或重试首轮。

刷新后可通过 `GET /sessions/{session_id}/title-job` 找回任务。通过 `GET /jobs/{title_job_id}` 获取标题状态、诊断与 result 中的 title/applied/usage；正式标题写入 Session 后发出 configuration.changed，会话及服务级 SSE 可通知刷新。job.status 也携带首轮 run_id。**不能在 run.finished 后停止所有标题观察**：继续监听会话/服务事件或轮询标题 Job，再 GET session。断线后直接读 Session/Job 即可恢复；生成期间手动 PATCH title 始终优先，Job.result.applied=false 表示未覆盖用户标题。

新的接受响应 title_usage 为 source=unavailable、计数 null；最终标题用量从 Job.result.usage 读取，且不并入 Run 用量。成功的幂等重放仍返回原接受快照（可能仍是临时标题），需要 GET 获取最新标题。历史 rc.68 幂等记录可以没有 title_job_id，保留当时的同步标题及用量。

模型配置仍须有效；workspace_id=null 创建无工作区会话，工作区首轮等待副本 ready，准备失败需核对 WorkingCopy/Job 诊断并恢复，不绕过隔离直接执行。首条图片仍先无 session_id 上传 Artifact 后引用。标题不启用业务工具，不注入项目文件/记忆，不开启远程 tracing；文本取前 4,000 字符，附件仅使用文件名/类型，原始历史完整保留。重启可恢复未完成标题 Job，但远端调用不能承诺恰好一次；失败 Job 可通过既有 resume 接口显式重试。

Idempotency-Key 必填，同键不同请求返回 409。Location/ETag 指向 Session，Run 和 Job 各有独立版本。详见 [rc.69 迁移](breaking-changes.md#rc68--rc69首轮优先与异步标题)。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [SessionFromMessage](api-models.md#sessionfrommessage)

```json
{"workspace_id":null,"execution_mode":"trusted_local","input":{"content_blocks":[{"type":"text","text":"修复账户查询的问题"}]},"mode":"build"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [SessionStarted](api-models.md#sessionstarted) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getSession`

`GET /api/v1/sessions/{session_id}` — 读取会话

读取会话。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Session](api-models.md#session) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getSessionTitleJob`

`GET /api/v1/sessions/{session_id}/title-job` — 通过会话 ID 找回标题 Job

只读接口，无需创建时的幂等键或原始响应。返回 `200 Job`，ETag 为 Job.version；可读取 status、diagnostics 及 result.title/applied/usage，失败后用 Job.id 调用既有 resume 接口。会话不存在或没有标题 Job（例如历史同步会话、导入/分叉）返回 404。session_id 为必填路径参数，无请求体。常规错误使用 ErrorResponse。

### `patchSession`

`PATCH /api/v1/sessions/{session_id}` — 更新会话默认设置或归档状态

模式和模型变更从下一轮生效。归档不删除消息，也不隐式取消活动运行；Plan 不会自动切换为 Build。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [SessionPatch](api-models.md#sessionpatch)

```json
{"title":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Session](api-models.md#session) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getSessionTree`

`GET /api/v1/sessions/{session_id}/tree` — 读取会话树

读取会话树。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [SessionTree](api-models.md#sessiontree) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `previewFork`

`POST /api/v1/sessions/{session_id}/fork-previews` — 预览按消息边界分叉

预览按消息边界分叉。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ForkPreviewCreate](api-models.md#forkpreviewcreate)

```json
{"message_id":"resource_01","expected_message_version":1}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [ForkPreview](api-models.md#forkpreview) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createFork`

`POST /api/v1/sessions/{session_id}/forks` — 创建独立的消息分叉会话

绑定未过期的预览、准确的历史摘要和显式选择的文件快照。无工作区时 file_snapshot_ref 明确为 null；有工作区时从 available_snapshots 查看文件状态并选择对应 ID。未完成的工具调用组只从新会话的模型输入投影中排除，原始历史仍保留。不克隆活动工具、审批或待完成写入。必须提供 Idempotency-Key；同键重试返回原 Job，不同键可以创建独立分支。源配置版本变化返回 412，摘要不匹配返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ForkCreate](api-models.md#forkcreate)

```json
{"preview_id":"resource_01","history_prefix_hash":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","file_snapshot_ref":"resource_01"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listCheckpoints`

`GET /api/v1/sessions/{session_id}/checkpoints` — 列出仍保留的恢复检查点

列出仍保留的根恢复检查点。后台按每执行线最近 100 个的可配置目标清理；在途运行保留全线，已结束执行保护每个 Run 的确认点、各命名空间最新点、子图父依赖和有效重放预览。保护依赖可使实际数量超过目标。protected_by 包含资源 ID，或 retention:namespace_head / retention:subgraph_parent / retention:branch_point 保留原因标记。过期或捕获期间被清理的检查点返回 410；分页快照中的旧条目不会保证检查点永久存在。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [CheckpointPage](api-models.md#checkpointpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 消息

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/sessions/{session_id}/messages` | [listMessages](#listmessages) |
| `GET` | `/messages/{message_id}` | [getMessage](#getmessage) |
| `GET` | `/messages/search` | [searchMessages](#searchmessages) |

### `listMessages`

`GET /api/v1/sessions/{session_id}/messages` — 列出会话消息

列出会话消息。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `role` | 查询参数 | 否 | `user / assistant / tool / system` | 按消息角色筛选。 |
| `invocation_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按调用 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [MessagePage](api-models.md#messagepage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getMessage`

`GET /api/v1/messages/{message_id}` — 读取一条已保存消息

读取一条已保存消息。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `message_id` | 路径 | 是 | [Id](api-models.md#id) | 消息 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Message](api-models.md#message) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `searchMessages`

`GET /api/v1/messages/search` — 搜索已保存消息

搜索已保存消息。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `query` | 查询参数 | 是 | 字符串 | 关键词或补全查询文本。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |
| `session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按会话 ID 筛选。 |
| `role` | 查询参数 | 否 | `user / assistant / tool / system` | 按消息角色筛选。 |
| `agent_name` | 查询参数 | 否 | 字符串 | 按 Agent 名称筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [MessageHitPage](api-models.md#messagehitpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 任务与执行

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/sessions/{session_id}/turns` | [listTurns](#listturns) |
| `POST` | `/sessions/{session_id}/turns` | [createTurn](#createturn) |
| `GET` | `/turns/{turn_id}` | [getTurn](#getturn) |
| `GET` | `/turns/{turn_id}/runs` | [listTurnRuns](#listturnruns) |
| `POST` | `/turns/{turn_id}/runs` | [retryTurn](#retryturn) |
| `GET` | `/runs/{run_id}` | [getRun](#getrun) |
| `GET` | `/runs/{run_id}/attempts` | [listAttempts](#listattempts) |
| `POST` | `/runs/{run_id}/inputs` | [submitRunInput](#submitruninput) |
| `POST` | `/runs/{run_id}/cancel` | [cancelRun](#cancelrun) |
| `POST` | `/runs/{run_id}/resume-previews` | [previewResume](#previewresume) |
| `POST` | `/runs/{run_id}/resume` | [resumeRun](#resumerun) |
| `GET` | `/runs/{run_id}/invocations` | [listInvocations](#listinvocations) |
| `GET` | `/invocations/{invocation_id}` | [getInvocation](#getinvocation) |

### `listTurns`

`GET /api/v1/sessions/{session_id}/turns` — 列出会话轮次

列出会话轮次。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [TurnPage](api-models.md#turnpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createTurn`

`POST /api/v1/sessions/{session_id}/turns` — 提交新的用户轮次

创建轮次及排队中的运行。busy_action=queue 时排在占用会话执行槽的运行之后；reject 时返回 409。本操作不会作为运行中引导使用。显式提及的 Agent 必须参与，权限校验拒绝请求时除外。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [TurnCreate](api-models.md#turncreate)

```json
{"input":{"content_blocks":[{"type":"text","text":"Review this module."}],"mentioned_agents":["code-reviewer"]},"mode":"plan","busy_action":"queue"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [RunAccepted](api-models.md#runaccepted) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getTurn`

`GET /api/v1/turns/{turn_id}` — 读取轮次

读取轮次。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `turn_id` | 路径 | 是 | [Id](api-models.md#id) | 轮次 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Turn](api-models.md#turn) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listTurnRuns`

`GET /api/v1/turns/{turn_id}/runs` — 列出轮次的执行记录

列出轮次的执行记录。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `turn_id` | 路径 | 是 | [Id](api-models.md#id) | 轮次 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [RunPage](api-models.md#runpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `retryTurn`

`POST /api/v1/turns/{turn_id}/runs` — 显式重试已结束的执行

创建通过 retry_of_run_id 关联原运行的新运行，要求被引用运行已进入终态。不克隆图执行状态，也不自动重复结果不确定的外部操作。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

会话必须空闲，且没有排队任务或待核对的外部效果。重试沿用同一 Turn，保留当前工作副本和原历史；工作流从同一不可变版本重新开始，并生成新的审批问题。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `turn_id` | 路径 | 是 | [Id](api-models.md#id) | 轮次 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [TurnRetry](api-models.md#turnretry)

```json
{"retry_of_run_id":"resource_01"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [RunAccepted](api-models.md#runaccepted) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listRunQuestions`

`GET /api/v1/runs/{run_id}/questions` — 读取持久问题及状态（D38）

返回所有问题状态，包括 pending、answer_received、answered、superseded、cancelled。事件过期不影响读取；answer_received 表示答案已接受，尚未在执行边界应用。

| 参数 | 位置 | 必填 | 说明 |
|---|---|---|---|
| `run_id` | 路径 | 是 | 所属 Run |
| `limit` | 查询参数 | 否 | 1–200，默认 50；固定视图后沿用首批页大小 |
| `cursor` | 查询参数 | 否 | 下一页游标 |
| `snapshot_cursor` | 查询参数 | 否 | 已捕获列表快照 |

200 返回 [RunQuestionPage](api-models.md#runquestionpage)。Run 不存在返回 404；过滤范围不符返回 400；列表快照过期返回 410。RunSnapshot 的 questions 续页链接绑定捕获时的视图，不能改为实时查询后拼接。

### `listRunInputs`

`GET /api/v1/runs/{run_id}/inputs` — 读取已接受输入及应用状态（D38）

返回 pending、applied、rejected、superseded 的完整 RunInput；只读查询不再次应用输入。原 POST 提交行为保持不变。

| 参数 | 位置 | 必填 | 说明 |
|---|---|---|---|
| `run_id` | 路径 | 是 | 所属 Run |
| `limit` | 查询参数 | 否 | 1–200，默认 50；固定视图后沿用首批页大小 |
| `cursor` | 查询参数 | 否 | 下一页游标 |
| `snapshot_cursor` | 查询参数 | 否 | 已捕获列表快照 |

200 返回 [RunInputPage](api-models.md#runinputpage)。Run 不存在返回 404；过滤范围不符返回 400；列表快照过期返回 410。RunSnapshot 的 inputs 首批、续页与业务事件游标属于同一视图。

### `getRun`

`GET /api/v1/runs/{run_id}` — 读取运行

读取运行。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Run](api-models.md#run) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listAttempts`

`GET /api/v1/runs/{run_id}/attempts` — 列出实际执行尝试

列出实际执行尝试。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [AttemptPage](api-models.md#attemptpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `submitRunInput`

`POST /api/v1/runs/{run_id}/inputs` — 提交运行中引导或所请求的输入

[离线备份恢复](../implementation/database-restoration.md)后，被恢复流程保留为 recovery_required 的 Run 允许补交已有问题的 answer；不会自动续跑，仍须以当前版本显式调用 resume。此例外不开放 steer，也不改变普通执行中断的输入规则。

当问题 reason 为 `mcp_elicitation` 时，以单个文本块提交 JSON，结构须符合该问题 input_schema 中的 `x-zeek-mcp-resume-schema`，例如 `{"responses":{"label":{"action":"accept","content":{"value":"amber"}}}}`；decline/cancel 不携带 content。响应键、动作、表单字段和非有限数字均校验，不下载外部 Schema。服务在所有待答问题解决后，将持久回答映射为原生中断恢复值。

steer 的 mentioned_agents 与正文中有效的已知 @提及会在下一代次强制调用对应子 Agent，仍受冻结目录和父级权限限制。answer 只解析问题答案，其 mentioned_agents 必须为空；需要新子任务时另行提交 steer。代码、引用、URL 和邮箱中的 @ 不触发委派。

持久保存待处理输入。引导仅在安全边界生效；普通 Agent 推进 generation，工作流及尚未完成 run_workflow 工具调用的对话保持代次和原生任务身份，在后续模型调用中应用引导并重新判断尚未派发的过时工具建议。已完成节点和待答问题保留；自由文本不会隐式修改类型化 State。answer 必须提供 question_id。旧代次迟到的执行结果保留用于审计，但不能触发新的派发。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [RunInputCreate](api-models.md#runinputcreate)

```json
{"kind":"steer","input":{"content_blocks":[{"type":"text","text":"example"}],"attachments":[],"mentioned_agents":[]},"expected_generation":1}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [RunInput](api-models.md#runinput) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `cancelRun`

`POST /api/v1/runs/{run_id}/cancel` — 取消运行

进入 cancelling 并停止派发，再清理进程树。外部结果不确定时进入 recovery_required；取消不能回滚远端写入。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [RunCancel](api-models.md#runcancel)

```json
{"expected_version":1,"expected_generation":1}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [RunAccepted](api-models.md#runaccepted) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `previewResume`

`POST /api/v1/runs/{run_id}/resume-previews` — 预览历史检查点重放

预览历史检查点重放。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ResumePreviewCreate](api-models.md#resumepreviewcreate)

```json
{"checkpoint_ref":{"thread_id":"resource_01","checkpoint_ns":"example","checkpoint_id":"resource_01","graph_version":"example","config_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"expected_generation":1}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [ResumePreview](api-models.md#resumepreview) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `resumeRun`

`POST /api/v1/runs/{run_id}/resume` — 继续执行或重放保留的检查点

continue 保留非终态运行的 ID，并开始新尝试。replay 在原执行线程上创建关联运行，必须提供 preview_id 和 impact_digest。只接受本执行线中仍保留且兼容的检查点，未知副作用须先核对。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [RunResume](api-models.md#runresume)

```json
{"expected_version":1,"expected_generation":1,"action":"continue","checkpoint_ref":{"thread_id":"resource_01","checkpoint_ns":"example","checkpoint_id":"resource_01","graph_version":"example","config_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [RunAccepted](api-models.md#runaccepted) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listInvocations`

`GET /api/v1/runs/{run_id}/invocations` — 列出 Agent 和工作流调用

列出 Agent 和工作流调用。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [InvocationPage](api-models.md#invocationpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getInvocation`

`GET /api/v1/invocations/{invocation_id}` — 读取调用

读取调用。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `invocation_id` | 路径 | 是 | [Id](api-models.md#id) | 调用 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Invocation](api-models.md#invocation) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 导出与分享

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `POST` | `/sessions/{session_id}/exports` | [exportSession](#exportsession) |
| `POST` | `/sessions/{session_id}/share-previews` | [previewShare](#previewshare) |
| `POST` | `/sessions/{session_id}/shares` | [createShare](#createshare) |

### `exportSession`

`POST /api/v1/sessions/{session_id}/exports` — 导出会话

导出会话。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ExportOptions](api-models.md#exportoptions)

```json
{"format":"markdown","include_subagent_details":false,"include_artifacts":false,"include_images":false}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `previewShare`

`POST /api/v1/sessions/{session_id}/share-previews` — 预览 Gist 发布内容

创建本地发布预览，默认可见性为 public；调用 createShare 前不会向网络发布。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [SharePreviewCreate](api-models.md#sharepreviewcreate)

```json
{"options":{"format":"markdown","include_subagent_details":false,"include_artifacts":false,"include_images":false},"visibility":"public"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [SharePreview](api-models.md#sharepreview) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createShare`

`POST /api/v1/sessions/{session_id}/shares` — 发布已确认的 Gist 预览

发布接受时检查精确预览摘要、可见性、会话和有效期；同一预览只建立一个 Job。接受后排队到期或会话新增消息不改变发布内容。Job.result 包含实际 Gist URL 和可见性。未知结果需要核对及显式恢复，不盲目重发。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ShareCreate](api-models.md#sharecreate)

```json
{"preview_id":"resource_01","content_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","credential_ref":"resource_01","visibility":"public"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 产物

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/runs/{run_id}/artifacts` | [listRunArtifacts](#listrunartifacts) |
| `POST` | `/artifacts` | [uploadArtifact](#uploadartifact) |
| `GET` | `/artifacts/{artifact_id}` | [getArtifact](#getartifact) |
| `GET` | `/artifacts/{artifact_id}/content` | [getArtifactContent](#getartifactcontent) |

### `listRunArtifacts`

`GET /api/v1/runs/{run_id}/artifacts` — 列出运行产物

列出运行产物，也包括本 Run 操作前后已记录快照的清单及目标文件产物；Operation 仍为 unknown 时同样可查询，以便取得核对所需 ID。不会逐个列出快照中的其他文件。新建快照产物的 origin.snapshot_role 标识 manifest 或 file，origin.snapshot_id 对应快照 ID；旧产物可能没有 role，可结合文件名和内容核对。列表沿用冻结分页，不因为查询而执行、补捕获或恢复文件。

同样返回本 Run 工作区外文件操作的前后产物，包括 unknown 操作已保存的证据及人工上传核对材料后生成的规范产物。origin.operation_id、run_id 和 file_stage 共同标识归属，人工材料来源另见 reconciled_from。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ArtifactPage](api-models.md#artifactpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `uploadArtifact`

`POST /api/v1/artifacts` — 上传输入图片、文本文件或待解析导入包

使用 multipart 上传。消息输入接受受支持的文本/图片 MIME 类型；导入用途可上传归档包，交由独立的安全导入流程处理。上传不等于文档解析或代码执行；执行服务大小限制和内容识别，超限返回 413。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`multipart/form-data` → [ArtifactUpload](api-models.md#artifactupload)

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Artifact](api-models.md#artifact) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getArtifact`

`GET /api/v1/artifacts/{artifact_id}` — 读取产物元数据

读取产物元数据。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `artifact_id` | 路径 | 是 | [Id](api-models.md#id) | 产物 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Artifact](api-models.md#artifact) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getArtifactContent`

`GET /api/v1/artifacts/{artifact_id}/content` — 下载不可变产物内容

按已保存的 MIME 类型、摘要、长度和附件文件名下载内容。支持单个字节区间，无效或不受支持的区间返回 416；不接受文件系统路径。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `artifact_id` | 路径 | 是 | [Id](api-models.md#id) | 产物 ID；ID 为不透明标识，不用于推导路径。 |
| `Range` | 请求头 | 否 | 字符串 | 仅支持一个字节区间，不支持多个区间。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/octet-stream` 二进制内容 | `X-Request-ID`, `Content-Disposition`, `Content-Length`, `Accept-Ranges` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 206 | `application/octet-stream` 二进制内容 | `Content-Range`, `Content-Length` |
| 416 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |

## 副作用核对

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/runs/{run_id}/operations` | [listRunOperations](#listrunoperations) |
| `GET` | `/operations/{operation_id}` | [getOperation](#getoperation) |
| `POST` | `/operations/{operation_id}/resolutions` | [resolveOperation](#resolveoperation) |

### `listRunOperations`

`GET /api/v1/runs/{run_id}/operations` — 列出副作用记录

列出副作用记录。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [OperationPage](api-models.md#operationpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getOperation`

`GET /api/v1/operations/{operation_id}` — 读取副作用记录

读取副作用记录。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `operation_id` | 路径 | 是 | [Id](api-models.md#id) | 操作 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Operation](api-models.md#operation) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `resolveOperation`

`POST /api/v1/operations/{operation_id}/resolutions` — 记录结果不确定操作的核对证据

Gist/Git Job 操作确认成功时，result 必须分别符合 ShareJobResult/GitJobResult，并匹配冻结预览的可见性，或 Git 的 operation_id、分支及预期结果 HEAD（commit 为已准备提交、push 为冻结本地 HEAD、pull 为冻结远端 HEAD）。缺失、格式错误或范围不符返回 422；Operation 仍为 unknown、版本不变，用户可以修正后重新提交。核对不会访问远端验证事实，证据仍由用户提供。

MCP 工具的 result 必须包含 artifact_id，引用可读取的原生 ToolMessage JSON，name 与本操作 tool_id 一致；MCP 协议轮次还须明确给出布尔 input_required，false 对应 CallToolResult，true 对应当前适配器支持的 InputRequiredResult 提问。接受 SDK 字段名或协议别名；仅状态续传、sampling 和 roots 不在当前适配器支持范围。已知工具产物必须属于本操作，不能拿另一操作的产物代替。格式/类型/归属错误返回 422，产物不存在 404，字节缺失或校验失败 503，提交前元数据变化 409，均不把操作写成成功。

结果产物与 evidence_artifact_ids 可以不同，两者都建立保留引用。成功核对后需要显式恢复 Run；已确认的 MCP 调用使用保存结果，提问答案只派发后续协议轮次。具体数据示例见[操作核对](../implementation/operations.md#mcp-回执与恢复i26g3)。

接受文件变更的 apply_reviewed_change 操作确认成功时，result 必须恰好包含 file_id、status="applied"、after_state，并与冻结 ChangeFile 完全一致；删除对应 after_state=null。校验区分 JSON 布尔与数值，不把 false 当成 0；不匹配返回 422，保留 unknown 及原版本，修正后可重新核对和恢复同一 Job。

工作副本中的 write_file/edit_file/delete_file/delete_directory 确认成功时，result 须包含匹配冻结动作的 operation_id、path、status="succeeded"、digest，以及 before/after 两侧各自的 snapshot_id、manifest_artifact_id、file_artifact_id；目录删除另需 before_tree_digest 与整数 deleted_entries。默认按完整快照校验：核对快照所属工作区/操作、产物归属、清单与全部文件字节、所有冻结变更路径的状态；目录删除还校验完整子树。

确实无法提供某侧快照时，调用方须明确设置 snapshot_status="unavailable"，并将该侧三个引用全部置 null；至少缺少一侧，其他侧继续严格校验。只把引用置空、保留悬空 ID、或将不完整结果标为 complete 都会被拒绝。服务保留这个历史缺口，不重捕获、推算或恢复丢失的快照；原任务可以在用户确认文件效果后显式继续，已完成效果不重复。后续消息的文件边界由正常快照流程重新捕获，不能追认成丢失的旧快照。

快照/产物不存在返回 404，字节缺失或损坏 503，身份/文件状态/回执格式不符 422，核对期间元数据或所属关系变化 409；失败保持 unknown。已验证快照及回执产物与证据在同一事务中建立保留引用。具体字段及缺失快照示例见[文件快照核对](../implementation/file-snapshots.md#文件工具回执与缺失快照i26g4b)。

受控进程确认成功时，result 可省略或为 null，服务会保存包含正确 process_id、exit_code=null、termination_reason="unknown"、两个日志引用为 null 的明确未知结果，不猜退出码或日志。提供对象时须包含 process_id、exit_code、termination_reason、stdout_artifact_id、stderr_artifact_id；退出码为整数或 null，日志引用为非空 ID 或 null。类型、进程/流归属、完整性不符为 422，产物不存在 404，字节缺失/损坏 503，进程仍运行或核对期间发生变化 409。可选 before_snapshot_id/after_snapshot_id 必须与命令冻结值一致，核对不重建缺失快照。提供的 ID 还须对应实际保留的快照、操作和工作副本项目，具有可验证清单产物及全部文件字节；事务内复核记录/所属关系并保留依赖。无法提供的快照字段可逐项省略，坏引用不能静默降级。

人工上传的日志在同一核对事务中生成新的完整进程输出产物，origin.reconciled_from 指向原上传产物，二者均保留；可从 Run 产物集合读回，也可按导出选项打包。客户端应使用响应中 Operation.result 的规范化结果和产物 ID。重试同一请求不会生成第二份产物或再次执行命令，详情见[进程核对](../implementation/processes.md#成功核对与原生续跑i26g4a)。

工作区外文件（kind=external_file）须提供 operation_id、path、root_path、status="succeeded"、digest 和 before_file_artifact_id/after_file_artifact_id，可选 artifact_status。身份、完整路径及根目录匹配冻结目标；原文匹配 expected_digest，创建/覆盖匹配冻结编码内容，原文可用时重新核算编辑。创建前引用、删除后引用和摘要必须为 null。默认要求原本存在的两侧提供可验证产物；显式 artifact_status="unavailable" 时，至少一侧原本存在的文件引用为 null，其余侧仍核验。编辑原文遗失时无法完整验证替换计算，保留人工确认的摘要及缺口。

已知产物匹配 Operation/Run/file_stage；人工上传文件经验证后生成带 reconciled_from 的规范工具产物，客户端使用响应中的 ID。核对不读取或修改当前外部文件，后续续跑不会覆盖用户后来的编辑。错误和事务保留规则与前述文件核对一致，详见[外部文件核对](../implementation/operations.md#工作区外文件与命令快照i26g4c)。

接收未知结果的核对证据，不重新执行动作，也不修改已确认的结果。confirmed_not_executed 仅使操作具备显式恢复条件，恢复时仍检查当前权限；abort 终止该动作的恢复流程。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `operation_id` | 路径 | 是 | [Id](api-models.md#id) | 操作 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [OperationResolution](api-models.md#operationresolution)

```json
{"expected_version":1,"action_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","outcome":"confirmed_succeeded","evidence_artifact_ids":["resource_01"],"note":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Operation](api-models.md#operation) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 后台进程

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/runs/{run_id}/processes` | [listRunProcesses](#listrunprocesses) |
| `GET` | `/processes/{process_id}` | [getProcess](#getprocess) |
| `POST` | `/processes/{process_id}/stop` | [stopProcess](#stopprocess) |

### `listRunProcesses`

本机 Shell 创建的进程已接入以下三个接口，具体工具参数、输出和恢复边界见[本机进程实现](../implementation/processes.md)。进程 ID 是服务资源身份，不能传入操作系统 PID。

`GET /api/v1/runs/{run_id}/processes` — 列出运行的受控进程

列出运行的受控进程。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ProcessPage](api-models.md#processpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getProcess`

`GET /api/v1/processes/{process_id}` — 读取受控进程

读取受控进程。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `process_id` | 路径 | 是 | [Id](api-models.md#id) | 进程 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Process](api-models.md#process) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `stopProcess`

`POST /api/v1/processes/{process_id}/stop` — 停止受控进程树

停止经过核验的执行器进程，不直接信任可能已复用的 PID。仅由作业持有的进程可将 expected_generation 设为 null；不开放 PTY 或 stdin 输入。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `process_id` | 路径 | 是 | [Id](api-models.md#id) | 进程 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ProcessStop](api-models.md#processstop)

```json
{"expected_version":1,"expected_generation":null}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [Process](api-models.md#process) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 事件与快照

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/runs/{run_id}/snapshot` | [getRunSnapshot](#getrunsnapshot) |
| `GET` | `/events` | [streamEvents](#streamevents) |

### `getRunSnapshot`

`GET /api/v1/runs/{run_id}/snapshot` — 读取一致的业务快照

返回一致的业务读取快照和事件游标，包含持久问题及已接受输入。超大集合通过绑定该快照的分页链接读取。检查点状态单独确认，不属于同一数据库事务。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [RunSnapshot](api-models.md#runsnapshot) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `streamEvents`

`GET /api/v1/events` — 订阅持久 SSE 事件

session_id 和 run_id 至多提供一个；均不提供时订阅全部本机服务事件。非空 Last-Event-ID 优先于 after，所选游标无效时拒绝请求，不回退。无游标时，运行订阅回放仍保留的事件，服务/会话订阅从当前位置开始；后两者应先建立事件流，再加载资源和历史。游标过期或所属 epoch 不匹配时，在发送流响应头前返回 410。响应头发送后若传输失败则关闭流，客户端使用最后收到的游标重连。传输格式为 SSE 文本，每个 data 字段包含一个 ServerEvent JSON 对象。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按会话 ID 筛选。 |
| `run_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按运行 ID 筛选。 |
| `after` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 从指定事件游标之后补发。 |
| `Last-Event-ID` | 请求头 | 否 | [Cursor](api-models.md#cursor) | 最后收到的 SSE id 所携带的不透明事件游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `text/event-stream` 字符串 | `X-Request-ID`, `Cache-Control` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 审批与授权

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/approvals` | [listApprovals](#listapprovals) |
| `GET` | `/approvals/{approval_id}` | [getApproval](#getapproval) |
| `POST` | `/approvals/{approval_id}/decisions` | [decideApproval](#decideapproval) |
| `GET` | `/grants` | [listGrants](#listgrants) |
| `GET` | `/grants/{grant_id}` | [getGrant](#getgrant) |
| `DELETE` | `/grants/{grant_id}` | [revokeGrant](#revokegrant) |

### `listApprovals`

`GET /api/v1/approvals` — 列出操作审批

列出操作审批。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `run_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按运行 ID 筛选。 |
| `job_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按作业 ID 筛选。 |
| `status` | 查询参数 | 否 | `pending / approved / rejected / superseded / expired` | 按状态筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ApprovalPage](api-models.md#approvalpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getApproval`

`GET /api/v1/approvals/{approval_id}` — 读取审批

读取审批。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `approval_id` | 路径 | 是 | [Id](api-models.md#id) | 审批 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Approval](api-models.md#approval) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `decideApproval`

`POST /api/v1/approvals/{approval_id}/decisions` — 批准、拒绝或编辑操作

首个有效 CAS 决定生效。正文 expected_version 检查 Approval.request_version，If-Match 独立检查 Approval.version。只有 allowed_decisions 包含 edit 时才能提交完整 edited_args；工具名固定，参数按 argument_schema 校验。

编辑会把旧审批标记为 superseded 并排队原生续跑；服务以新参数生成新操作/请求版本并重新判断权限。仍需确认时通过 approval.request 事件发布新审批，因此当前响应的 new_approval_id 可为 null。高危动作继续逐次确认，旧批准和 Grant 不授权新参数。文件写入、Shell 和 Agent MCP 调用可提供编辑，其他动作以实际返回的 allowed_decisions 为准。

必须提供 Idempotency-Key；同键不同语义返回 409。批准不保证执行成功，目标内容或实时权限改变仍可能阻止派发。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `approval_id` | 路径 | 是 | [Id](api-models.md#id) | 审批 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ApprovalDecision](api-models.md#approvaldecision)

```json
{"expected_version":1,"decision":"approve","action_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","grant_scope":"none"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ApprovalDecisionResult](api-models.md#approvaldecisionresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listGrants`

`GET /api/v1/grants` — 列出可复用授权

列出可复用授权。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `scope` | 查询参数 | 否 | [Scope](api-models.md#scope) | 按作用域类型筛选。 |
| `scope_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按作用域 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [GrantPage](api-models.md#grantpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getGrant`

`GET /api/v1/grants/{grant_id}` — 读取可复用授权

读取可复用授权。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `grant_id` | 路径 | 是 | [Id](api-models.md#id) | 授权 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Grant](api-models.md#grant) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `revokeGrant`

`DELETE /api/v1/grants/{grant_id}` — 撤销可复用授权

记录撤销并保留审计历史。撤销影响后续工具派发，包括继承该授权的子调用。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `grant_id` | 路径 | 是 | [Id](api-models.md#id) | 授权 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 文件审核与 Git

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/working-copies/{copy_id}` | [getWorkingCopy](#getworkingcopy) |
| `GET` | `/working-copies/{copy_id}/changesets` | [listChangeSets](#listchangesets) |
| `POST` | `/working-copies/{copy_id}/changesets` | [createChangeSet](#createchangeset) |
| `GET` | `/changesets/{changeset_id}` | [getChangeSet](#getchangeset) |
| `GET` | `/changesets/{changeset_id}/files` | [listChangeFiles](#listchangefiles) |
| `POST` | `/changesets/{changeset_id}/decisions` | [decideChanges](#decidechanges) |
| `POST` | `/changesets/{changeset_id}/apply` | [applyChanges](#applychanges) |
| `POST` | `/changesets/{changeset_id}/abandon` | [abandonChangeApply](#abandonchangeapply) |
| `POST` | `/workspaces/{workspace_id}/git-operations` | [createGitOperation](#creategitoperation) |

### `getWorkingCopy`

`GET /api/v1/working-copies/{copy_id}` — 读取会话工作副本

读取会话工作副本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `copy_id` | 路径 | 是 | [Id](api-models.md#id) | 工作副本 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [WorkingCopy](api-models.md#workingcopy) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listChangeSets`

`GET /api/v1/working-copies/{copy_id}/changesets` — 列出工作副本变更提案

列出工作副本变更提案。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `copy_id` | 路径 | 是 | [Id](api-models.md#id) | 工作副本 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ChangeSetPage](api-models.md#changesetpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createChangeSet`

`POST /api/v1/working-copies/{copy_id}/changesets` — 冻结可供审核的变更提案

创建空闲副本的持久采集 Job，预留期间阻止新 Run；完成后 JobResult 返回 changeset_id。默认使用累计基线，refresh_target_base=true 显式读取原目录当前状态作为新基线，不能同时传 base_snapshot_id。刷新不修改项目文件。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `copy_id` | 路径 | 是 | [Id](api-models.md#id) | 工作副本 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ChangeSetCreate](api-models.md#changesetcreate)

```json
{}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getChangeSet`

`GET /api/v1/changesets/{changeset_id}` — 读取变更提案

读取变更提案。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | 路径 | 是 | [Id](api-models.md#id) | 变更提案 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ChangeSet](api-models.md#changeset) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listChangeFiles`

`GET /api/v1/changesets/{changeset_id}/files` — 列出文件级变更

列出文件级变更。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | 路径 | 是 | [Id](api-models.md#id) | 变更提案 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ChangeFilePage](api-models.md#changefilepage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `decideChanges`

`POST /api/v1/changesets/{changeset_id}/decisions` — 接受或拒绝所选文件变更

接受或拒绝所选文件变更。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | 路径 | 是 | [Id](api-models.md#id) | 变更提案 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ChangeSetDecision](api-models.md#changesetdecision)

```json
{"expected_version":1,"changeset_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision":"accept","selection":{"all":true}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ChangeSet](api-models.md#changeset) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `applyChanges`

`POST /api/v1/changesets/{changeset_id}/apply` — 将已接受的变更应用到原目录

校验冻结提案和完整 expected_target_states。该对象按相对路径索引；rename 同时声明旧路径状态与新路径 null。整批预检发现冲突时零写入，中途冲突停止余项；只有成功路径推进累计基线。 只允许应用已接受的文件变更；重命名作为一个整体处理。逐文件应用记录提供部分完成结果和冲突信息，不自动执行 commit 或 push。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | 路径 | 是 | [Id](api-models.md#id) | 变更提案 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ChangeSetApply](api-models.md#changesetapply)

```json
{"expected_version":1,"changeset_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","selection":{"all":true},"expected_target_states":{}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createGitOperation`

`POST /api/v1/workspaces/{workspace_id}/git-operations` — 执行显式 Git 写操作

明确指定工作区 ID 或其工作副本 ID、分支和 expected_head。后者为完整 Git 对象 ID，首次提交可用 unborn；本操作不使用 If-Match。原目录提交只使用冻结的暂存内容；分离 HEAD 的工作副本提交使用合格文件的当前改动，branch 必须为 HEAD。push/pull 必须指定单一 URL 的已配置 remote 和远端分支。pull 要求干净目录且只快进到捕获的远端提交；main/master 强推逐次审批并绑定 force-with-lease。未知结果先核对 Operation，再显式恢复同一 Job。必须提供 Idempotency-Key，同键不同语义返回 409。详见[Git 写入](../implementation/git-writes.md)。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | 路径 | 是 | [Id](api-models.md#id) | 工作区 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [GitOperationCreate](api-models.md#gitoperationcreate)

```json
{"action":"commit","target":"workspace_01","branch":"main","expected_head":"unborn","message":"Initial commit"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## Agent 配置

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/agents` | [listAgents](#listagents) |
| `POST` | `/agents` | [createAgent](#createagent) |
| `GET` | `/agents/{agent_id}` | [getAgent](#getagent) |
| `PATCH` | `/agents/{agent_id}` | [patchAgent](#patchagent) |
| `DELETE` | `/agents/{agent_id}` | [deleteAgent](#deleteagent) |

### `listAgents`

`GET /api/v1/agents` — 列出 Agent

列出当前作用域的有效 Agent：内置、用户、项目同名覆盖按优先级选择；已禁用的高层定义不回退到低层。分页冻结来源版本，逐个资源返回诊断。当前实现与运行绑定边界见[Agent 实施说明](../implementation/agents.md)。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [AgentPage](api-models.md#agentpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createAgent`

`POST /api/v1/agents` — 创建Agent

创建或启用外部端点只授权其声明的目标和用途，缺少前置条件时会报告诊断。只能修改可写来源层；来源字段采用规范化 API 字段，不直接接收厂商构造函数参数。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [AgentCreate](api-models.md#agentcreate)

```json
{"definition":{"name":"example","type":"main","description":"example","system_prompt":"example"},"write_scope":{"scope":"user"},"enabled":true}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Agent](api-models.md#agent) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getAgent`

`GET /api/v1/agents/{agent_id}` — 读取Agent

读取 Agent 的稳定身份、来源版本与诊断。extends: builtin 的未声明字段保持省略；effective_tools 仅列已注册工具，不能据此推断所有执行后端都允许这些工具。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `agent_id` | 路径 | 是 | [Id](api-models.md#id) | Agent ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Agent](api-models.md#agent) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchAgent`

`PATCH /api/v1/agents/{agent_id}` — 更新Agent

省略字段保持不变。提供 definition 时替换该来源的整份定义，列表整体替换而非追加。活动运行保留接受时的配置快照，但仍立即检查授权撤销和工具禁用。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `agent_id` | 路径 | 是 | [Id](api-models.md#id) | Agent ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [AgentPatch](api-models.md#agentpatch)

```json
{"definition":{"name":"example","type":"main","description":"example","system_prompt":"example"}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Agent](api-models.md#agent) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deleteAgent`

`DELETE /api/v1/agents/{agent_id}` — 删除Agent

仅删除可写来源中的定义。资源仍被引用或属于内置资源时，返回依赖或权限错误；审计记录及仍被引用的不可变版本继续保留。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `agent_id` | 路径 | 是 | [Id](api-models.md#id) | Agent ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## Provider 与模型

执行模型 Profile 支持 `context_window_tokens`（输入/输出共享总窗口）和 `max_output_tokens`（输出上限）；服务以两者差值限制输入与压缩。窗口须大于输出上限。兼容旧字段 `max_input_tokens`，其含义仍为已经预留输出的输入额度；新旧字段须恰好填写一种，不接受显式 null。Provider PATCH 的 definition 仍整项替换，切换写法时移除旧字段。

配置随 Run 接受冻结，修改只影响后续新运行。实际 Context 返回总窗口、实际输出上限和可用输入额度；摘要/意图的较小输出上限按真实调用读回。详见[窗口与旧配置兼容](../implementation/context-limits.md)。

ModelProfile 可设置 `reasoning: true` 和 `reasoning_effort`；可选 `reasoning_effort_levels` 声明该模型的可用档位。省略强度或填写 null 使用 Provider 默认；空档位列表表示未知，允许用户显式指定，不能把未知当成不支持。非空列表必须包含请求档位。配置经现有 Provider 创建/PATCH 保存，Context 读回本次请求强度。三协议分别由原生适配器映射为 Chat 的 reasoning_effort、Responses 的 reasoning.effort、Anthropic 的 output_config.effort；自定义端点仍须实际支持该参数。

`vision` 和 `image_media_types` 以具体模型及用户设置为准，LangChain 目录的多模态标注不作为硬限制。V1 输入范围继续为文本＋图片；用户启用图片后按原生格式传递，确实无法转换或端点拒绝时显式报告，不伪装为成功或静默删除本轮图片。详见[模型接入规则](../implementation/model-integration.md)。

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/provider-integrations` | [listProviderIntegrations](#listproviderintegrations) |
| `GET` | `/provider-integrations/{integration_id}` | [getProviderIntegration](#getproviderintegration) |
| `GET` | `/providers` | [listProviders](#listproviders) |
| `POST` | `/providers` | [createProvider](#createprovider) |
| `GET` | `/providers/{provider_id}` | [getProvider](#getprovider) |
| `PATCH` | `/providers/{provider_id}` | [patchProvider](#patchprovider) |
| `DELETE` | `/providers/{provider_id}` | [deleteProvider](#deleteprovider) |
| `GET` | `/providers/{provider_id}/models` | [listProviderModels](#listprovidermodels) |
| `POST` | `/providers/{provider_id}/models/discover` | [discoverProviderModels](#discoverprovidermodels) |
| `POST` | `/providers/{provider_id}/tests` | [testProvider](#testprovider) |

### `listProviderIntegrations`

`GET /api/v1/provider-integrations` — 查询服务内置的 Provider 接入类型。

无参数，一次返回随服务发布的完整有界目录，当前为 83 项；不分页、不导入可选 SDK、不发现远端模型、不创建已配置 Provider。返回目录 revision、来源链接与条目，ETag 为当前响应内容摘要。

implementation_status=available 只表示适配器已实现，凭据、端点和实际模型能力仍需配置与验证。pending 表示尚无运行适配器，不能将其静默改走别的协议。当前 13 项复用核心客户端，70 项使用独立 SDK worker，共 83 available / 0 pending。新增 Fireworks、Together、xAI 与 Perplexity；后者可显式选择 openai_chat 或 openai_responses，函数工具须使用支持它们的 Responses 模型。available 不表示对应 SDK 环境已经安装，I07m3e 另接入 Cerebras、Nebius、SambaNova 和 Upstage，协议均为 openai_chat，详见[四种接入](../implementation/additional-sdk-adapters.md)及[此前四种接入](../implementation/partner-sdk-adapters.md)。I07m3f 另接入 MistralAI、Baseten、ClovaX，沿用 openai_chat 和完整 SDK 锁；特殊基址与错误分类见[此前接入](../implementation/mistral-baseten-clova.md)。I07m3g 已接入 NVIDIA 标准 NIM Chat，使用固定 SDK 1.4.3、明确的模型和基址；不启用隐式发现/改址或 202 轮询，见[NVIDIA 接入](../implementation/nvidia-sdk.md)。I07m3h 新增 AIMLAPI、Crusoe、Featherless AI、Doubleword，首批 LangChain 0.3 组合已接通；沿用 openai_chat，安装和能力边界见[此前接入](../implementation/legacy-sdk-adapters.md)。I07m3i 增加十种社区 SDK，仍为 openai_chat；较大依赖、旧版本及 Telnyx 独立依赖组合见[此前说明](../implementation/expanded-community-sdk.md)。I07m3j 新增 Apertis、Amazon Nova 和 Sarvam，沿用 openai_chat；Sarvam 使用根地址和专用认证头，Apertis/Sarvam 有两层版本校验，详见[本批说明](../implementation/native-client-sdk.md)。

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | application/json [ProviderIntegrationCatalog](api-models.md#providerintegrationcatalog) | X-Request-ID、ETag |
| 400 / 403 / 404 / 422 / 429 / 500 / 503 | application/json [ErrorResponse](api-models.md#errorresponse) | X-Request-ID |

### `getProviderIntegration`

`GET /api/v1/provider-integrations/{integration_id}` — 查询一个内置接入类型。

路径参数 integration_id 必填，使用目录中的稳定 ID，例如 chatopenai、chatanthropic、vllm。未知 ID 返回 404。返回的 package/import_path 供管理员核查真实集成，不能作为自动安装或动态 Python 导入指令。default_base_urls 是建议根地址；实际创建 Provider 仍须显式填写 base_url。

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | application/json [ProviderIntegration](api-models.md#providerintegration) | X-Request-ID、ETag |
| 400 / 403 / 404 / 422 / 429 / 500 / 503 | application/json [ErrorResponse](api-models.md#errorresponse) | X-Request-ID |

ProviderDefinition 可选 integration_id；省略/null 保留原自定义协议配置，不改变旧序列化。填写时必须选择已实现且支持该 protocol 的条目，否则 422。接入类型变更参与项目激活指纹和逐请求冻结目标核验；端点建议不覆盖用户地址，也不改变 vision/reasoning 等具体模型声明。

AzureChatOpenAI 使用 `integration_id=azurechatopenai`、`protocol=openai_chat` 和 `azure_openai.api_version`，不得填写非空 sdk_runtime_ref。base_url 为资源根/明确代理前缀，model_profiles[].name 为部署名；API 版本参与项目激活摘要及冻结目标校验。连接测试和 Run 走相同原生工厂；部署发现暂返回 422 model_capability_unsupported，GET models 仍读回手动声明部署。Entra/管理端发现不在本次支持范围，配置和兼容性见 [Azure 接入](../implementation/azure-openai.md)。

ChatDeepSeek 新增 sdk_runtime_ref 前置条件，引用显式安装的不可变环境；缺失、损坏或平台不符时返回 sdk_runtime_unavailable 诊断并阻止模型派发。该字段随运行冻结并参与项目激活指纹。既有三协议配置省略/null 时返回结构保持原样，详见[SDK 安装](../implementation/sdk-runtimes.md)及[API 兼容性记录](breaking-changes.md)。

### `listProviders`

`GET /api/v1/providers` — 列出模型提供方

列出模型提供方。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ProviderPage](api-models.md#providerpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createProvider`

`POST /api/v1/providers` — 创建模型提供方

创建或启用外部端点只授权其声明的目标和用途，缺少前置条件时会报告诊断。只能修改可写来源层；来源字段采用规范化 API 字段，不直接接收厂商构造函数参数。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ProviderCreate](api-models.md#providercreate)

```json
{"definition":{"name":"example","protocol":"openai_chat","base_url":"https://example.com/api","model_profiles":[]},"write_scope":{"scope":"user"},"enabled":false}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Provider](api-models.md#provider) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getProvider`

`GET /api/v1/providers/{provider_id}` — 读取模型提供方

读取模型提供方。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | 路径 | 是 | [Id](api-models.md#id) | 模型提供方 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Provider](api-models.md#provider) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchProvider`

`PATCH /api/v1/providers/{provider_id}` — 更新模型提供方

省略字段保持不变。提供 definition 时替换该来源的整份定义，列表整体替换而非追加。活动运行保留接受时的配置快照，但仍立即检查授权撤销和工具禁用。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | 路径 | 是 | [Id](api-models.md#id) | 模型提供方 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [ProviderPatch](api-models.md#providerpatch)

```json
{"definition":{"name":"example","protocol":"openai_chat","base_url":"https://example.com/api","model_profiles":[]}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Provider](api-models.md#provider) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deleteProvider`

`DELETE /api/v1/providers/{provider_id}` — 删除模型提供方

仅删除可写来源中的定义。资源仍被引用或属于内置资源时，返回依赖或权限错误；审计记录及仍被引用的不可变版本继续保留。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | 路径 | 是 | [Id](api-models.md#id) | 模型提供方 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listProviderModels`

`GET /api/v1/providers/{provider_id}/models` — 读取缓存或手动声明的模型配置

只读返回手动声明或已缓存的发现数据，不触发可能计费的连接测试。远端发现刷新须显式调用 models/discover。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | 路径 | 是 | [Id](api-models.md#id) | 模型提供方 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ModelPage](api-models.md#modelpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `discoverProviderModels`

`POST /api/v1/providers/{provider_id}/models/discover` — 刷新远端模型发现数据

通过配置端点刷新该提供方的模型发现数据。发现失败不会删除手动模型定义。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | 路径 | 是 | [Id](api-models.md#id) | 模型提供方 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ModelDiscover](api-models.md#modeldiscover)

```json
{}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `testProvider`

`POST /api/v1/providers/{provider_id}/tests` — 执行最小提供方连接测试

执行最小提供方连接测试。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | 路径 | 是 | [Id](api-models.md#id) | 模型提供方 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ProviderTest](api-models.md#providertest)

```json
{"test_kind":"chat"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## Skill

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/skills` | [listSkills](#listskills) |
| `POST` | `/skills` | [createSkill](#createskill) |
| `GET` | `/skills/{skill_id}` | [getSkill](#getskill) |
| `PATCH` | `/skills/{skill_id}` | [patchSkill](#patchskill) |
| `DELETE` | `/skills/{skill_id}` | [deleteSkill](#deleteskill) |
| `POST` | `/skills/validations` | [validateSkill](#validateskill) |
| `POST` | `/skills/import-plans` | [planSkillImport](#planskillimport) |

### `listSkills`

`GET /api/v1/skills` — 列出技能

列出技能。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [SkillPage](api-models.md#skillpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createSkill`

`POST /api/v1/skills` — 创建技能

创建或启用外部端点只授权其声明的目标和用途，缺少前置条件时会报告诊断。只能修改可写来源层；来源字段采用规范化 API 字段，不直接接收厂商构造函数参数。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [SkillCreate](api-models.md#skillcreate)

```json
{"definition":{"name":"example","description":"example","body":"example"},"write_scope":{"scope":"user"},"enabled":true}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Skill](api-models.md#skill) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getSkill`

`GET /api/v1/skills/{skill_id}` — 读取技能

读取技能。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `skill_id` | 路径 | 是 | [Id](api-models.md#id) | 技能 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Skill](api-models.md#skill) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchSkill`

`PATCH /api/v1/skills/{skill_id}` — 更新技能

省略字段保持不变。提供 definition 时替换该来源的整份定义，列表整体替换而非追加。活动运行保留接受时的配置快照，但仍立即检查授权撤销和工具禁用。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `skill_id` | 路径 | 是 | [Id](api-models.md#id) | 技能 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [SkillPatch](api-models.md#skillpatch)

```json
{"definition":{"name":"example","description":"example","body":"example"}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Skill](api-models.md#skill) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deleteSkill`

`DELETE /api/v1/skills/{skill_id}` — 删除技能

仅删除可写来源中的定义。资源仍被引用或属于内置资源时，返回依赖或权限错误；审计记录及仍被引用的不可变版本继续保留。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `skill_id` | 路径 | 是 | [Id](api-models.md#id) | 技能 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `validateSkill`

`POST /api/v1/skills/validations` — 校验技能定义

校验技能定义。

**请求正文**：`application/json` → [SkillValidation](api-models.md#skillvalidation)

```json
{"definition":{"name":"example","description":"example","body":"example"}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ValidationResult](api-models.md#validationresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `planSkillImport`

`POST /api/v1/skills/import-plans` — 准备技能导入计划

准备技能导入计划。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ImportPlanCreate](api-models.md#importplancreate)

```json
{"source_ref":{"kind":"local","path":"example"},"write_scope":{"scope":"user"},"conflict_policy":"reject"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [InstallationPlan](api-models.md#installationplan) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## MCP 与 OAuth

当前主 Agent MCP 执行使用冻结目录和稳定工具 ID；启用目录工具后，仍需对应会话连接就绪及调用审批。Agent 可用工具选择器及执行边界见 [MCP 运行接入](../implementation/mcp-connections.md#主-agent-工具与持久询问i19f)。原生 MCP 提问通过既有 RunQuestion/inputs 接口完成。OAuth 授权事务、回调、持久令牌与原生刷新已接入；懒连接、隔离及最终联调状态以任务清单为准。

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/mcp-servers` | [listMcpServers](#listmcpservers) |
| `POST` | `/mcp-servers` | [createMcpServer](#createmcpserver) |
| `GET` | `/mcp-servers/{server_id}` | [getMcpServer](#getmcpserver) |
| `PATCH` | `/mcp-servers/{server_id}` | [patchMcpServer](#patchmcpserver) |
| `DELETE` | `/mcp-servers/{server_id}` | [deleteMcpServer](#deletemcpserver) |
| `GET` | `/mcp-servers/{server_id}/connections` | [listMcpConnections](#listmcpconnections) |
| `POST` | `/mcp-servers/{server_id}/connections` | [createMcpConnection](#createmcpconnection) |
| `DELETE` | `/mcp-servers/{server_id}/connections` | [closeMcpConnection](#closemcpconnection) |
| `GET` | `/mcp-servers/{server_id}/tools` | [listMcpTools](#listmcptools) |
| `PATCH` | `/mcp-tools/{tool_id}` | [patchMcpTool](#patchmcptool) |
| `POST` | `/mcp-servers/{server_id}/authorizations` | [createMcpAuthorization](#createmcpauthorization) |
| `GET` | `/authorizations/{authorization_id}` | [getAuthorization](#getauthorization) |
| `GET` | `/authorizations/{authorization_id}/callback` | [completeAuthorizationCallback](#completeauthorizationcallback) |

### `listMcpServers`

`GET /api/v1/mcp-servers` — 列出 MCP 服务

列出 MCP 服务。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [McpServerPage](api-models.md#mcpserverpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createMcpServer`

`POST /api/v1/mcp-servers` — 创建MCP 服务

创建或启用外部端点只授权其声明的目标和用途，缺少前置条件时会报告诊断。只能修改可写来源层；来源字段采用规范化 API 字段，不直接接收厂商构造函数参数。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [McpServerCreate](api-models.md#mcpservercreate)

```json
{"name":"example","connection":{"transport":"stdio","command":"example","execution_mode":"trusted_local","trusted_host":false},"write_scope":{"scope":"user"},"enabled":false}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [McpServer](api-models.md#mcpserver) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getMcpServer`

`GET /api/v1/mcp-servers/{server_id}` — 读取MCP 服务

读取MCP 服务。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [McpServer](api-models.md#mcpserver) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchMcpServer`

`PATCH /api/v1/mcp-servers/{server_id}` — 更新MCP 服务

省略字段保持不变。提供 definition 时替换该来源的整份定义，列表整体替换而非追加。活动运行保留接受时的配置快照，但仍立即检查授权撤销和工具禁用。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [McpServerPatch](api-models.md#mcpserverpatch)

```json
{"name":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [McpServer](api-models.md#mcpserver) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deleteMcpServer`

`DELETE /api/v1/mcp-servers/{server_id}` — 删除MCP 服务

仅删除可写来源中的定义。资源仍被引用或属于内置资源时，返回依赖或权限错误；审计记录及仍被引用的不可变版本继续保留。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listMcpConnections`

`GET /api/v1/mcp-servers/{server_id}/connections` — 列出会话持有的 MCP 连接

列出会话持有的 MCP 连接。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按会话 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [McpConnectionPage](api-models.md#mcpconnectionpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createMcpConnection`

`POST /api/v1/mcp-servers/{server_id}/connections` — 为会话连接 MCP 服务

先创建受管理的连接资源，再异步发现工具。stdio 启动和网络访问须通过配置用途及执行策略检查；新发现的工具在目录确认并逐项启用前不可使用。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

响应的 `job_id` 指向持久启动任务。任务先等待审批，批准后才开始连接；可通过 Job 的 `approval_ids` 读取待审内容。同一服务器与会话共享一个连接资源，重复的有效连接请求不会再创建进程。连接状态和 Job 结果分别读回；历史启动已核对成功但当前连接丢失时，Job 可返回 `disconnected`，不会擅自重新启动。

隔离 stdio 使用已安装的固定 Linux 镜像和会话副本；无工作区时使用会话专属空目录。cwd 使用 /workspace 或其内部路径。workspace_access 默认只读，显式 workspace_full 仍受会话/Agent 权限上限约束。服务生成 execution_context.environment_id，客户端创建请求不得自行指定。镜像、目录身份及挂载范围冻结在启动审批中，变更后需重新连接。具体可用网络与平台验证边界见[容器执行](../implementation/containers.md)。

I26g4d 修正：会话有活动 Run 时，workspace_full 挂载还须满足该 Run 的全部冻结权限上限；随后放宽用户/项目或 Agent 权限不能扩大旧运行。检查发生在连接接受和实际启动前，被只读上限排除的请求返回 403 permission_denied，已批准的启动也不能绕过。原先错误放行的部分请求由 201 改为 403，迁移方式见[兼容性记录](breaking-changes.md)。

`network_targets` 声明精确 host/port 及可选 allow_private，并纳入同一次启动审批。空列表不提供出口代理；配置变化需重新连接。服务经受控代理连接获准目标，逐次复核 DNS 地址和当前授权，不挂载 Docker socket。普通宿主 stdio 不接受非空 network_targets，以免把声明误当作宿主网络隔离。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [McpConnectionCreate](api-models.md#mcpconnectioncreate)

```json
{"session_id":"resource_01","execution_context":{"mode":"trusted_local","trusted_host_mcp":false}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [McpConnection](api-models.md#mcpconnection) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `closeMcpConnection`

`DELETE /api/v1/mcp-servers/{server_id}/connections` — 关闭会话持有的 MCP 连接

If-Match 检查由 server_id 和 session_id 选定的连接。只关闭该连接的进程/客户端上下文，不关闭全局连接或其他会话的连接。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `session_id` | 查询参数 | 是 | [Id](api-models.md#id) | 按会话 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listMcpTools`

`GET /api/v1/mcp-servers/{server_id}/tools` — 列出已发现的 MCP 工具

默认返回服务器的共享已发现目录。指定 session_id 时，新快照只在该会话持有对应 ready/idle 连接时返回目录；未连接、已断连返回空列表，会话不存在返回 404。读取不会发起连接或重新发现。游标绑定会话筛选条件，断连后仍可读完已捕获的分页；工具启用、目录批准与调用权限独立判断。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按会话 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [McpToolPage](api-models.md#mcptoolpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchMcpTool`

`PATCH /api/v1/mcp-tools/{tool_id}` — 更新指定目录版本的工具启用状态

启用工具不等于授予高危操作权限。首次执行前必须通过审批确认准确的目录摘要；工具 Schema 变化后，之前的目录确认失效。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `tool_id` | 路径 | 是 | [Id](api-models.md#id) | 工具 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [McpToolPatch](api-models.md#mcptoolpatch)

```json
{"enabled":false,"catalog_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [McpTool](api-models.md#mcptool) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createMcpAuthorization`

`POST /api/v1/mcp-servers/{server_id}/authorizations` — 开始外部 MCP OAuth 授权事务

响应可以先返回 pending 和空 authorization_url；先读取 Location，再根据已有服务事件订阅中的 mcp.status 变化重新读取资源，获取浏览器地址。事件本身不携带授权 URL。callback_url 是该服务器的稳定本机回调地址，可用于预注册客户端；每次授权有独立事务 ID 和单次 state。默认等待回调 600 秒，全服务最多 20 个待完成事务，可通过用户配置的 settings.oauth.authorization_ttl_seconds / pending_authorizations 调整。一个服务器同时只允许一个待完成事务。系统钥匙环不可用时在外发请求前失败，不启用明文存储。

使用配置的 OAuth 库完成发现和 PKCE，返回本地授权事务及可用的浏览器授权地址。这是服务访问外部提供方的授权，不是 CoreService 客户端登录。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | 路径 | 是 | [Id](api-models.md#id) | MCP 服务 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [AuthorizationCreate](api-models.md#authorizationcreate)

```json
{}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Authorization](api-models.md#authorization) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getAuthorization`

`GET /api/v1/authorizations/{authorization_id}` — 读取外部 OAuth 授权事务

读取外部 OAuth 授权事务。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `authorization_id` | 路径 | 是 | [Id](api-models.md#id) | 授权事务 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Authorization](api-models.md#authorization) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `completeAuthorizationCallback`

`GET /api/v1/authorizations/{authorization_id}/callback` — 完成已校验的外部 OAuth 回调

优先使用 Authorization.callback_url，路径可为事务 ID 或返回的稳定回调别名；state 必须准确对应一个待完成事务。重复查询参数、重复回调、过期 state 均拒绝。原生库验证可选的 RFC 9207 iss；code/error 恰一。回调被接受后令牌交换继续由服务持有，即使发起 HTTP 请求的客户端断开也不会自动重发。服务重启会将未完成事务标为失败，重新授权使用新事务；已持久化令牌可继续使用。响应禁止缓存且不反射提供方错误说明。

这是 GET 只读语义的协议回调例外。必须匹配准确的单次 state 和待完成事务，code 与 error 必须且只能提供一个。令牌交换在服务端完成，不返回令牌，也不跟随任意重定向；此接口不用于通用客户端认证。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `authorization_id` | 路径 | 是 | [Id](api-models.md#id) | 授权事务 ID；ID 为不透明标识，不用于推导路径。 |
| `state` | 查询参数 | 是 | 字符串 | OAuth 单次授权事务的 state。 |
| `code` | 查询参数 | 否 | 字符串 | OAuth 授权码，与 error 二选一。 |
| `error` | 查询参数 | 否 | 字符串 | OAuth 提供方返回的错误码，与 code 二选一。 |
| `error_description` | 查询参数 | 否 | 字符串 | OAuth 提供方返回的错误说明。 |
| `iss` | 查询参数 | 否 | 字符串 | 提供方返回的 issuer，由原生库与发现元数据校验。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [OAuthCallbackResult](api-models.md#oauthcallbackresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 工作流

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/workflows` | [listWorkflows](#listworkflows) |
| `POST` | `/workflows` | [createWorkflow](#createworkflow) |
| `GET` | `/workflows/{workflow_id}` | [getWorkflow](#getworkflow) |
| `PATCH` | `/workflows/{workflow_id}` | [patchWorkflow](#patchworkflow) |
| `DELETE` | `/workflows/{workflow_id}` | [deleteWorkflow](#deleteworkflow) |
| `GET` | `/workflows/{workflow_id}/versions` | [listWorkflowVersions](#listworkflowversions) |
| `GET` | `/workflows/{workflow_id}/versions/{version_id}` | [getWorkflowVersion](#getworkflowversion) |
| `POST` | `/workflows/{workflow_id}/versions` | [createWorkflowVersion](#createworkflowversion) |
| `POST` | `/workflow-validations` | [validateWorkflow](#validateworkflow) |
| `POST` | `/workflow-conversions` | [convertWorkflow](#convertworkflow) |
| `POST` | `/workflows/{workflow_id}/runs` | [runWorkflow](#runworkflow) |

### `listWorkflows`

`GET /api/v1/workflows` — 列出工作流

列出工作流。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [WorkflowPage](api-models.md#workflowpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createWorkflow`

`POST /api/v1/workflows` — 创建工作流

创建或启用外部端点只授权其声明的目标和用途，缺少前置条件时会报告诊断。只能修改可写来源层；来源字段采用规范化 API 字段，不直接接收厂商构造函数参数。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [WorkflowCreate](api-models.md#workflowcreate)

```json
{"name":"example","write_scope":{"scope":"user"},"document":{"schema_version":"zeek.workflow/1","id":"reviewed-note","version":"1.0.0","$defs":{"Topic":{"type":"object","required":["topic"],"properties":{"topic":{"type":"string","minLength":1}},"additionalProperties":false},"Draft":{"type":"object","required":["text"],"properties":{"text":{"type":"string"}},"additionalProperties":false},"Score":{"type":"object","required":["accepted"],"properties":{"accepted":{"type":"boolean"}},"additionalProperties":false},"Decision":{"type":"object","required":["approved"],"properties":{"approved":{"type":"boolean"}},"additionalProperties":false}},"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"state_schema":{"type":"object","properties":{"reports":{"type":"object","additionalProperties":{"type":"string"}}},"additionalProperties":false},"reducers":{"reports":{"kind":"merge_disjoint"}},"entry":"draft","nodes":{"draft":{"type":"agent","agent_ref":"builtin:build","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"topic":{"from":"/input/topic"}},"prompt":"Write a short note for the supplied topic."},"score":{"type":"agent","agent_ref":"builtin:code-reviewer","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Score"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Review the note and return whether it is clear and complete.","on_error":{"mode":"skip","replacement_output":{"accepted":false}}},"route":{"type":"branch","input_schema":{"$ref":"#/$defs/Score"},"bindings":{"accepted":{"from":"/nodes/score/output/accepted"}},"rules":[{"when":{"var":"/input/accepted"},"to":"approve"}],"default_to":"draft"},"approve":{"type":"approval","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Decision"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Approve this note for formatting.","decision_field":"approved","on_reject":"terminate"},"format":{"type":"mcp_tool","server_ref":"local-format","tool_name":"format_note","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/draft/output/text"}}},"summarize":{"type":"subgraph","workflow_ref":"builtin/text-summary@1.0.0","workflow_digest":"sha256:2222222222222222222222222222222222222222222222222222222222222222","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/format/output/text"}},"state_writes":{"reports":{"summary":{"from":"/output/text"}}}}},"edges":[{"from":"draft","to":"score"},{"from":"score","to":"route"},{"from":"approve","to":"format"},{"from":"format","to":"summarize"},{"from":"summarize","to":"END"}],"loops":[{"id":"improve","counter":"improve_iteration","entry":"draft","back_edge":{"from":"route","to":"draft"},"initial":0,"max_iterations":3,"on_exhausted":"pause"}],"output_bindings":{"text":{"from":"/nodes/summarize/output/text"}}},"enabled":false}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Workflow](api-models.md#workflow) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getWorkflow`

`GET /api/v1/workflows/{workflow_id}` — 读取工作流

读取工作流。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | 路径 | 是 | [Id](api-models.md#id) | 工作流 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Workflow](api-models.md#workflow) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchWorkflow`

`PATCH /api/v1/workflows/{workflow_id}` — 更新工作流

省略字段保持不变。提供 definition 时替换该来源的整份定义，列表整体替换而非追加。活动运行保留接受时的配置快照，但仍立即检查授权撤销和工具禁用。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | 路径 | 是 | [Id](api-models.md#id) | 工作流 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [WorkflowPatch](api-models.md#workflowpatch)

```json
{"name":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Workflow](api-models.md#workflow) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deleteWorkflow`

`DELETE /api/v1/workflows/{workflow_id}` — 删除工作流

仅删除可写来源中的定义。资源仍被引用或属于内置资源时，返回依赖或权限错误；审计记录及仍被引用的不可变版本继续保留。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | 路径 | 是 | [Id](api-models.md#id) | 工作流 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listWorkflowVersions`

`GET /api/v1/workflows/{workflow_id}/versions` — 列出不可变工作流版本

列出不可变工作流版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | 路径 | 是 | [Id](api-models.md#id) | 工作流 ID；ID 为不透明标识，不用于推导路径。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [WorkflowVersionPage](api-models.md#workflowversionpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getWorkflowVersion`

`GET /api/v1/workflows/{workflow_id}/versions/{version_id}` — 读取不可变工作流版本

读取不可变工作流版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | 路径 | 是 | [Id](api-models.md#id) | 工作流 ID；ID 为不透明标识，不用于推导路径。 |
| `version_id` | 路径 | 是 | [Id](api-models.md#id) | 版本 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [WorkflowVersion](api-models.md#workflowversion) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createWorkflowVersion`

`POST /api/v1/workflows/{workflow_id}/versions` — 校验并保存新的工作流版本

校验并保存新的工作流版本。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | 路径 | 是 | [Id](api-models.md#id) | 工作流 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [WorkflowVersionCreate](api-models.md#workflowversioncreate)

```json
{"source":{"format":"json","document":{"schema_version":"zeek.workflow/1","id":"reviewed-note","version":"1.0.0","$defs":{"Topic":{"type":"object","required":["topic"],"properties":{"topic":{"type":"string","minLength":1}},"additionalProperties":false},"Draft":{"type":"object","required":["text"],"properties":{"text":{"type":"string"}},"additionalProperties":false},"Score":{"type":"object","required":["accepted"],"properties":{"accepted":{"type":"boolean"}},"additionalProperties":false},"Decision":{"type":"object","required":["approved"],"properties":{"approved":{"type":"boolean"}},"additionalProperties":false}},"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"state_schema":{"type":"object","properties":{"reports":{"type":"object","additionalProperties":{"type":"string"}}},"additionalProperties":false},"reducers":{"reports":{"kind":"merge_disjoint"}},"entry":"draft","nodes":{"draft":{"type":"agent","agent_ref":"builtin:build","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"topic":{"from":"/input/topic"}},"prompt":"Write a short note for the supplied topic."},"score":{"type":"agent","agent_ref":"builtin:code-reviewer","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Score"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Review the note and return whether it is clear and complete.","on_error":{"mode":"skip","replacement_output":{"accepted":false}}},"route":{"type":"branch","input_schema":{"$ref":"#/$defs/Score"},"bindings":{"accepted":{"from":"/nodes/score/output/accepted"}},"rules":[{"when":{"var":"/input/accepted"},"to":"approve"}],"default_to":"draft"},"approve":{"type":"approval","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Decision"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Approve this note for formatting.","decision_field":"approved","on_reject":"terminate"},"format":{"type":"mcp_tool","server_ref":"local-format","tool_name":"format_note","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/draft/output/text"}}},"summarize":{"type":"subgraph","workflow_ref":"builtin/text-summary@1.0.0","workflow_digest":"sha256:2222222222222222222222222222222222222222222222222222222222222222","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/format/output/text"}},"state_writes":{"reports":{"summary":{"from":"/output/text"}}}}},"edges":[{"from":"draft","to":"score"},{"from":"score","to":"route"},{"from":"approve","to":"format"},{"from":"format","to":"summarize"},{"from":"summarize","to":"END"}],"loops":[{"id":"improve","counter":"improve_iteration","entry":"draft","back_edge":{"from":"route","to":"draft"},"initial":0,"max_iterations":3,"on_exhausted":"pause"}],"output_bindings":{"text":{"from":"/nodes/summarize/output/text"}}}}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [WorkflowVersion](api-models.md#workflowversion) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `validateWorkflow`

`POST /api/v1/workflow-validations` — 校验工作流源定义

输入有效时返回校验结果；定义无效时返回 422 和诊断。V1 节点类型为 agent、branch、approval、mcp_tool、subgraph；type=code 始终返回 node_type_not_supported，绝不将 YAML 作为本机可执行代码。

**请求正文**：`application/json` → [WorkflowValidation](api-models.md#workflowvalidation)

```json
{"source":{"format":"json","document":{"schema_version":"zeek.workflow/1","id":"reviewed-note","version":"1.0.0","$defs":{"Topic":{"type":"object","required":["topic"],"properties":{"topic":{"type":"string","minLength":1}},"additionalProperties":false},"Draft":{"type":"object","required":["text"],"properties":{"text":{"type":"string"}},"additionalProperties":false},"Score":{"type":"object","required":["accepted"],"properties":{"accepted":{"type":"boolean"}},"additionalProperties":false},"Decision":{"type":"object","required":["approved"],"properties":{"approved":{"type":"boolean"}},"additionalProperties":false}},"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"state_schema":{"type":"object","properties":{"reports":{"type":"object","additionalProperties":{"type":"string"}}},"additionalProperties":false},"reducers":{"reports":{"kind":"merge_disjoint"}},"entry":"draft","nodes":{"draft":{"type":"agent","agent_ref":"builtin:build","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Topic"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"topic":{"from":"/input/topic"}},"prompt":"Write a short note for the supplied topic."},"score":{"type":"agent","agent_ref":"builtin:code-reviewer","model_ref":"provider:default","permission":"workspace_readonly","tools":[],"input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Score"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Review the note and return whether it is clear and complete.","on_error":{"mode":"skip","replacement_output":{"accepted":false}}},"route":{"type":"branch","input_schema":{"$ref":"#/$defs/Score"},"bindings":{"accepted":{"from":"/nodes/score/output/accepted"}},"rules":[{"when":{"var":"/input/accepted"},"to":"approve"}],"default_to":"draft"},"approve":{"type":"approval","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Decision"},"bindings":{"text":{"from":"/nodes/draft/output/text"}},"prompt":"Approve this note for formatting.","decision_field":"approved","on_reject":"terminate"},"format":{"type":"mcp_tool","server_ref":"local-format","tool_name":"format_note","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/draft/output/text"}}},"summarize":{"type":"subgraph","workflow_ref":"builtin/text-summary@1.0.0","workflow_digest":"sha256:2222222222222222222222222222222222222222222222222222222222222222","input_schema":{"$ref":"#/$defs/Draft"},"output_schema":{"$ref":"#/$defs/Draft"},"bindings":{"text":{"from":"/nodes/format/output/text"}},"state_writes":{"reports":{"summary":{"from":"/output/text"}}}}},"edges":[{"from":"draft","to":"score"},{"from":"score","to":"route"},{"from":"approve","to":"format"},{"from":"format","to":"summarize"},{"from":"summarize","to":"END"}],"loops":[{"id":"improve","counter":"improve_iteration","entry":"draft","back_edge":{"from":"route","to":"draft"},"initial":0,"max_iterations":3,"on_exhausted":"pause"}],"output_bindings":{"text":{"from":"/nodes/summarize/output/text"}}}}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ValidationResult](api-models.md#validationresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `convertWorkflow`

`POST /api/v1/workflow-conversions` — 将会话、YAML 或图转换为草案

YAML/图格式互转返回 200；从会话推断工作流可能返回 202 和持久作业，不会自动保存或运行草案。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [WorkflowConversion](api-models.md#workflowconversion)

```json
{"source":"conversation","target":"yaml","session_id":"resource_01"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [WorkflowConversionResult](api-models.md#workflowconversionresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `Location` |

### `runWorkflow`

`POST /api/v1/workflows/{workflow_id}/runs` — 运行指定的工作流版本

运行指定的工作流版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | 路径 | 是 | [Id](api-models.md#id) | 工作流 ID；ID 为不透明标识，不用于推导路径。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [WorkflowRunCreate](api-models.md#workflowruncreate)

```json
{"version_id":"resource_01","session_id":"resource_01","input":{},"debug":false,"busy_action":"queue"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [RunAccepted](api-models.md#runaccepted) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 记忆

2026-09-14：主 Agent 已可通过 `remember_memory` 工具即时保存本轮用户明确要求记住的事实。客户端仍发送普通 Turn，并通过本节 API 读写 Memory；没有新增工具执行 HTTP 入口。来源、权限、工具返回值与恢复边界见[即时记忆写入](../implementation/memory-tools.md)。

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/memories` | [listMemories](#listmemories) |
| `POST` | `/memories` | [createMemory](#creatememory) |
| `GET` | `/memories/{memory_id}` | [getMemory](#getmemory) |
| `PATCH` | `/memories/{memory_id}` | [patchMemory](#patchmemory) |
| `DELETE` | `/memories/{memory_id}` | [deleteMemory](#deletememory) |
| `POST` | `/memory-search` | [searchMemories](#searchmemories) |
| `GET` | `/memory-extraction-jobs` | [listMemoryJobs](#listmemoryjobs) |
| `POST` | `/memory-index-jobs` | [rebuildMemoryIndex](#rebuildmemoryindex) |
| `GET` | `/memory-index-jobs` | [listMemoryIndexJobs](#listmemoryindexjobs) |
| `POST` | `/memory-index-jobs/{job_id}/cancel` | [cancelMemoryIndexJob](#cancelmemoryindexjob) |

### `listMemories`

`GET /api/v1/memories` — 列出记忆

省略 workspace_id 时列出用户级记忆；提供时只列出该工作区记忆。上下文中的用户/工作区联合检索另行处理。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [MemoryPage](api-models.md#memorypage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `createMemory`

`POST /api/v1/memories` — 创建记忆

创建或启用外部端点只授权其声明的目标和用途，缺少前置条件时会报告诊断。只能修改可写来源层；来源字段采用规范化 API 字段，不直接接收厂商构造函数参数。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [MemoryCreate](api-models.md#memorycreate)

```json
{"content":"example","category":"preference","never_forget":false}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Memory](api-models.md#memory) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getMemory`

`GET /api/v1/memories/{memory_id}` — 读取记忆

读取记忆。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `memory_id` | 路径 | 是 | [Id](api-models.md#id) | 记忆 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Memory](api-models.md#memory) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchMemory`

`PATCH /api/v1/memories/{memory_id}` — 更新记忆

省略字段保持不变。提供 definition 时替换该来源的整份定义，列表整体替换而非追加。活动运行保留接受时的配置快照，但仍立即检查授权撤销和工具禁用。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `memory_id` | 路径 | 是 | [Id](api-models.md#id) | 记忆 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [MemoryPatch](api-models.md#memorypatch)

```json
{"content":"example"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Memory](api-models.md#memory) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deleteMemory`

`DELETE /api/v1/memories/{memory_id}` — 删除记忆

删除记忆前，先持久记录对旧提取来源的抑制信息，再移除 Store 值和搜索投影。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `memory_id` | 路径 | 是 | [Id](api-models.md#id) | 记忆 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `searchMemories`

`POST /api/v1/memory-search` — 执行记忆关键词或语义搜索

auto 仅在已配置时使用语义搜索，否则采用关键词搜索。显式请求 semantic 但未配置 embedding 时返回 dependency_unavailable。结果会从 Store 重读并检查当前删除抑制；工作区范围必须提供 workspace_id。

**请求正文**：`application/json` → [MemorySearch](api-models.md#memorysearch)

```json
{"query":"example","scope":"user","mode":"auto","limit":5}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [MemorySearchResult](api-models.md#memorysearchresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listMemoryJobs`

`GET /api/v1/memory-extraction-jobs` — 列出异步记忆提取作业

列出异步记忆提取作业。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按会话 ID 筛选。 |
| `status` | 查询参数 | 否 | [JobStatus](api-models.md#jobstatus) | 按状态筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [JobPage](api-models.md#jobpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 凭据

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `POST` | `/credentials` | [createCredential](#createcredential) |
| `GET` | `/credentials/{credential_id}` | [getCredential](#getcredential) |
| `DELETE` | `/credentials/{credential_id}` | [deleteCredential](#deletecredential) |

### `createCredential`

`POST /api/v1/credentials` — 保存加密秘密值或环境变量引用

system_keyring 使用系统保存的主密钥，并在数据库中保存密文；env 只保存环境变量名称。不提供应用主口令或明文回退，敏感输入不会出现在日志、事件或响应中。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [CredentialCreate](api-models.md#credentialcreate)

```json
{"source":"env","kind":"provider_api_key","write_scope":{"scope":"user"},"env_var":"OPENAI_API_KEY"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Credential](api-models.md#credential) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getCredential`

`GET /api/v1/credentials/{credential_id}` — 读取凭据可用性，不返回秘密值

读取凭据可用性，不返回秘密值。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `credential_id` | 路径 | 是 | [Id](api-models.md#id) | 凭据 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Credential](api-models.md#credential) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deleteCredential`

`DELETE /api/v1/credentials/{credential_id}` — 撤销凭据引用

撤销所选凭据引用。移除 env 引用不会修改宿主环境变量，也不返回秘密值。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `credential_id` | 路径 | 是 | [Id](api-models.md#id) | 凭据 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## Plugin 与安装

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/plugins` | [listPlugins](#listplugins) |
| `GET` | `/plugins/{plugin_id}` | [getPlugin](#getplugin) |
| `PATCH` | `/plugins/{plugin_id}` | [patchPlugin](#patchplugin) |
| `DELETE` | `/plugins/{plugin_id}` | [deletePlugin](#deleteplugin) |
| `POST` | `/plugins/import-plans` | [planPluginImport](#planpluginimport) |
| `GET` | `/installation-plans/{plan_id}` | [getInstallationPlan](#getinstallationplan) |
| `POST` | `/installation-plans/{plan_id}/execute` | [executeInstallationPlan](#executeinstallationplan) |

### `listPlugins`

`GET /api/v1/plugins` — 列出已安装插件

列出已安装插件。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `workspace_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按工作区 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [PluginPage](api-models.md#pluginpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getPlugin`

`GET /api/v1/plugins/{plugin_id}` — 读取已安装插件

读取已安装插件。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plugin_id` | 路径 | 是 | [Id](api-models.md#id) | 插件 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Plugin](api-models.md#plugin) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `patchPlugin`

`PATCH /api/v1/plugins/{plugin_id}` — 启用或禁用已安装插件

启用或禁用已安装插件。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plugin_id` | 路径 | 是 | [Id](api-models.md#id) | 插件 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**请求正文**：`application/json` → [PluginPatch](api-models.md#pluginpatch)

```json
{"enabled":false}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Plugin](api-models.md#plugin) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `deletePlugin`

`DELETE /api/v1/plugins/{plugin_id}` — 停用并移除未被引用的插件

要求不存在活动的依赖执行或反向依赖。移除安装并安排清理不再被引用的产物，不直接删除共享环境。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plugin_id` | 路径 | 是 | [Id](api-models.md#id) | 插件 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 204 | 无 | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `planPluginImport`

`POST /api/v1/plugins/import-plans` — 准备插件安装计划

准备插件安装计划。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ImportPlanCreate](api-models.md#importplancreate)

```json
{"source_ref":{"kind":"local","path":"example"},"write_scope":{"scope":"user"},"conflict_policy":"reject"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [InstallationPlan](api-models.md#installationplan) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getInstallationPlan`

`GET /api/v1/installation-plans/{plan_id}` — 读取安装计划

读取安装计划。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plan_id` | 路径 | 是 | [Id](api-models.md#id) | 计划 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [InstallationPlan](api-models.md#installationplan) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `executeInstallationPlan`

`POST /api/v1/installation-plans/{plan_id}/execute` — 执行已确认的安装计划

要求计划摘要尚未过期且所需审批均已通过。依赖安装到独立环境或镜像，不安装到 CoreService 环境。安装失败不会激活部分组件；拒绝包含 code 节点的 V1 工作流。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plan_id` | 路径 | 是 | [Id](api-models.md#id) | 计划 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [InstallationExecute](api-models.md#installationexecute)

```json
{"plan_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expected_version":1}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [JobAccepted](api-models.md#jobaccepted) | `X-Request-ID`, `Location` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 工作流调试

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/runs/{run_id}/debug/state` | [getDebugState](#getdebugstate) |
| `GET` | `/runs/{run_id}/debug/breakpoints` | [getBreakpoints](#getbreakpoints) |
| `PUT` | `/runs/{run_id}/debug/breakpoints` | [setBreakpoints](#setbreakpoints) |
| `POST` | `/runs/{run_id}/debug/step` | [stepWorkflow](#stepworkflow) |
| `POST` | `/runs/{run_id}/debug/updates` | [updateDebugState](#updatedebugstate) |

### `getDebugState`

`GET /api/v1/runs/{run_id}/debug/state` — 检查可公开的工作流状态

检查可公开的工作流状态。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `graph_path` | 查询参数 | 否 | array<string> | 按图路径选择状态范围。 |
| `checkpoint_id` | 查询参数 | 否 | [Id](api-models.md#id) | 选择保留的检查点 ID。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [DebugState](api-models.md#debugstate) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getBreakpoints`

`GET /api/v1/runs/{run_id}/debug/breakpoints` — 读取工作流断点

读取工作流断点。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [BreakpointSet](api-models.md#breakpointset) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `setBreakpoints`

`PUT /api/v1/runs/{run_id}/debug/breakpoints` — 替换工作流断点

替换工作流断点。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 同一逻辑修改使用同一键；相同键配合不同语义输入返回 409。 |

**请求正文**：`application/json` → [BreakpointsUpdate](api-models.md#breakpointsupdate)

```json
{"breakpoints":[]}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [BreakpointSet](api-models.md#breakpointset) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `stepWorkflow`

`POST /api/v1/runs/{run_id}/debug/step` — 推进一个图执行超步

要求运行已暂停且检查点已确认。并行节点以同一个 super-step 一起推进，不提供 Python 逐行调试。只有声明为可调试的子图才支持内部断点。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [DebugStep](api-models.md#debugstep)

```json
{"expected_version":1,"expected_generation":1,"checkpoint_ref":{"thread_id":"resource_01","checkpoint_ns":"example","checkpoint_id":"resource_01","graph_version":"example","config_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 202 | `application/json` [RunAccepted](api-models.md#runaccepted) | `X-Request-ID`, `Location`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `updateDebugState`

`POST /api/v1/runs/{run_id}/debug/updates` — 应用类型化状态编辑或失败节点替代输出

只允许修改已声明可编辑的字段。skip 必须提供符合目标输出 Schema 的替代值。update_state 创建图状态分支，不回滚文件，也不克隆执行线程。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | 路径 | 是 | [Id](api-models.md#id) | 运行 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [DebugUpdate](api-models.md#debugupdate)

```json
{"expected_version":1,"expected_generation":1,"checkpoint_ref":{"thread_id":"resource_01","checkpoint_ns":"example","checkpoint_id":"resource_01","graph_version":"example","config_digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"mode":"update","values":{}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [DebugState](api-models.md#debugstate) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 上下文

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/sessions/{session_id}/context` | [getSessionContext](#getsessioncontext) |
| `GET` | `/invocations/{invocation_id}/context` | [getInvocationContext](#getinvocationcontext) |
| `GET` | `/sessions/{session_id}/context/pins` | [getContextPins](#getcontextpins) |
| `PUT` | `/sessions/{session_id}/context/pins` | [setContextPins](#setcontextpins) |
| `POST` | `/sessions/{session_id}/context/compressions` | [compressContext](#compresscontext) |
| `POST` | `/sessions/{session_id}/context/clear` | [clearContext](#clearcontext) |

### `getSessionContext`

`GET /api/v1/sessions/{session_id}/context` — 读取会话的有效输入上下文

读取当前 epoch 最近捕获的原生模型输入上下文；首次调用前返回 404，GET 不触发模型或 embedding。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Context](api-models.md#context) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getInvocationContext`

`GET /api/v1/invocations/{invocation_id}/context` — 读取调用的上下文投影

读取调用的上下文投影。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `invocation_id` | 路径 | 是 | [Id](api-models.md#id) | 调用 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Context](api-models.md#context) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getContextPins`

`GET /api/v1/sessions/{session_id}/context/pins` — 读取固定消息 ID 集合

读取固定消息 ID 集合。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ContextPins](api-models.md#contextpins) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `setContextPins`

`PUT /api/v1/sessions/{session_id}/context/pins` — 替换固定消息 ID 集合

If-Match 检查固定消息集合的版本。固定操作保留合法的工具调用组；固定输入超出模型预算时，运行等待用户输入，不静默丢弃固定消息。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 同一逻辑修改使用同一键；相同键配合不同语义输入返回 409。 |

**请求正文**：`application/json` → [ContextPinsUpdate](api-models.md#contextpinsupdate)

```json
{"message_ids":[]}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ContextPins](api-models.md#contextpins) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `compressContext`

`POST /api/v1/sessions/{session_id}/context/compressions` — 预览或应用上下文压缩

预览冻结来源与固定集合，默认 30 分钟有效；生成或应用时历史/Context 修订变化返回 412，过期返回 410。压缩保留窗口之前的完整非固定前缀，没有可压缩前缀返回 422。应用返回 `kind=projection` 的未来上下文。兼容的活动普通对话 Run 返回 `effective_at=next_model_call`，在下一次模型调用边界核对并采用精确前缀；否则返回 `next_turn`。已派发请求不变，暂停的 Run 仍需显式恢复；根工作流、重放、子 Agent 和旧版本 Run 保留原输入。新增固定来源或摘要校验失败时保留原文并记录诊断。GET context 仍返回实际模型调用记录。`tokens_before/after` 为对话投影估算；预览 `usage` 为摘要调用真实用量，缺失不记零。

If-Match 检查有效上下文版本。apply 必须提供匹配的预览和 expected_context_version，原始历史保持保留。预览可能调用配置的摘要模型，因此要求幂等键。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ContextCompression](api-models.md#contextcompression)

```json
{"action":"preview","expected_context_version":3}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [CompressionResult](api-models.md#compressionresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `clearContext`

`POST /api/v1/sessions/{session_id}/context/clear` — 清空有效上下文并保留历史

If-Match 检查有效上下文版本。立即推进 context_epoch；若有活动运行，则安排在下一轮生效。不删除记忆或原始消息。 If-Match 必须匹配本操作目标资源的版本，正文 expected_version 须与之一致；审批的 request_version 独立检查，不受此一致性要求约束。版本针对本操作指定的资源，不自动使用父会话版本。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | 路径 | 是 | [Id](api-models.md#id) | 会话 ID；ID 为不透明标识，不用于推导路径。 |
| `If-Match` | 请求头 | 是 | 字符串 | 资源的强 ETag，例如 "3"；具体版本目标见本操作说明。 |
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [ContextClear](api-models.md#contextclear)

```json
{"expected_context_version":1}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [ContextClearResult](api-models.md#contextclearresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 412 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 428 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 命令与补全

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/commands` | [listCommands](#listcommands) |
| `POST` | `/commands/execute` | [executeCommand](#executecommand) |
| `GET` | `/catalogs/{kind}` | [getCatalog](#getcatalog) |

### `listCommands`

`GET /api/v1/commands` — 列出内置命令元数据

列出内置命令元数据。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按会话 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [CommandPage](api-models.md#commandpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `executeCommand`

`POST /api/v1/commands/execute` — 执行内置命令

等同于对应的类型化资源操作，不能绕过权限。目标动作使用 CAS 时，修改类命令须提供 expected_version。/fork 和 /export 可返回预览或作业；/clear 保留历史，模式切换从下一轮生效。 必须提供 Idempotency-Key。同一幂等键对应不同语义输入时返回 409。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | 请求头 | 是 | 字符串 | 标识一次逻辑动作的稳定键；语义输入不变时，重试须复用此键。 |

**请求正文**：`application/json` → [CommandExecute](api-models.md#commandexecute)

```json
{"name":"help","args":{}}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [CommandResult](api-models.md#commandresult) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 413 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 415 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `getCatalog`

`GET /api/v1/catalogs/{kind}` — 读取补全候选项

读取补全候选项。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `kind` | 路径 | 是 | `agents / models / skills / mcp / commands` | 需要读取的资源类别。 |
| `limit` | 查询参数 | 否 | 整数 | 每页条数，默认 50，最大 200。 |
| `cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 继续读取下一页的游标。 |
| `snapshot_cursor` | 查询参数 | 否 | [Cursor](api-models.md#cursor) | 绑定固定分页快照的游标。 |
| `query` | 查询参数 | 否 | 字符串 | 关键词或补全查询文本。 |
| `session_id` | 查询参数 | 否 | [Id](api-models.md#id) | 按会话 ID 筛选。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [CatalogPage](api-models.md#catalogpage) | `X-Request-ID` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

## 后台作业

| 方法 | 路径 | 操作标识 |
|---|---|---|
| `GET` | `/jobs/{job_id}` | [getJob](#getjob) |
| `GET` | `/jobs/{job_id}/operations` | [listJobOperations](#listjoboperations) |
| `POST` | `/jobs/{job_id}/resume` | [resumeJob](#resumejob) |

### `getJob`

`GET /api/v1/jobs/{job_id}` — 读取后台作业状态与结果

读取后台作业状态与结果。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `job_id` | 路径 | 是 | [Id](api-models.md#id) | 作业 ID；ID 为不透明标识，不用于推导路径。 |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/json` [Job](api-models.md#job) | `X-Request-ID`, `ETag` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |

### `listJobOperations`

`GET /api/v1/jobs/{job_id}/operations` — Job 所属副作用记录。

需要 job_id；可选 limit（1–200，默认 50）、cursor、snapshot_cursor。采用固定分页快照，默认不混入其他 Job/Run 操作。200 返回 [OperationPage](api-models.md#operationpage)；Job 不存在返回 404，过期分页返回 410。

### `resumeJob`

`POST /api/v1/jobs/{job_id}/resume` — 显式恢复失败或待核对的后台任务。

需要 Idempotency-Key、当前 Job 的 If-Match，正文 [JobResume](api-models.md#jobresume) 的 expected_version 与 ETag 一致。202 返回 [JobAccepted](api-models.md#jobaccepted) 和 Location；未知、在途、已 abort 的副作用或不可恢复 Job 状态返回 409；旧版本 412、缺少 ETag 428、正文版本不一致 422。原 Job/载荷保持不变，相同幂等请求重放。

D54–D58：导出/分享冻结接受时历史；附件选项返回 ZIP，Gist 只带选中 UTF-8 文本且明确排除二进制。预览默认 30 分钟、一份预览一个发布任务；接受后的排队到期不阻止执行。发布未知结果先通过 Operation resolutions 核对，再显式 resume；成功结果复用，仅确认未执行者可重发。详见[导出、分享与恢复](../implementation/exports.md)。

D59–D62：自动记忆检索在每次模型调用前更新，用户/当前项目共享 Top-K；retrieval_enabled 与自动提取独立，max_injected_tokens 默认 2048。预算按完整记忆块估算，超限整条跳过；检索故障自动路径诊断降级、显式读取仍返回错误。Context 返回实际调用的来源版本和摘要，估算与提供方用量分开，历史记录不随记忆删除重写。详见[实现边界](../implementation/context-memory.md)。

### `abandonChangeApply`

`POST /api/v1/changesets/{changeset_id}/abandon`

先核对中断 apply 的全部 unknown/running Operation，再显式放弃剩余文件。接口取消旧 Job 并返回 202 JobAccepted，后台只结算已成功项、推进相应基线并释放工作区，不派发剩余文件。

请求使用 [ChangeSetAbandon](api-models.md#changesetabandon)，If-Match 和 expected_version 必须匹配 ChangeSet 当前版本，changeset_digest 绑定提案，Idempotency-Key 必填。存在未知结果、仍在运行或没有匹配的中断任务返回 409；版本冲突 412；其他错误沿用标准 ErrorResponse。

具体提案、前后内容、结构依赖、冲突、恢复及放弃流程见[审核实施说明](../implementation/changesets.md)。

## 历史重放补充

### `previewResume`

`POST /api/v1/runs/{run_id}/resume-previews`

先通过 `GET /api/v1/sessions/{session_id}/checkpoints` 读取保留的根检查点，再提交 `ResumePreviewCreate`：正文 expected_generation 及所选 checkpoint_ref。If-Match 指定原 Run 版本，请求要求 Idempotency-Key；返回 201 ResumePreview。预检要求会话没有活动或排队 Run，原 Run 已结束；暂停任务先继续或显式取消。归档会话不接受重放。

预览返回影响摘要、有效期、当前工作副本快照、比较基点、changed_paths、既往 Operation ID 和可能重复副作用的说明。filesystem_action 固定为 keep_current_copy。差异比较不能解释成检查点的文件回滚指令。

随后调用已有 `POST /api/v1/runs/{run_id}/resume`，传入 action=replay、相同 checkpoint_ref、preview_id 和 impact_digest；If-Match 与正文 expected_version 匹配原 Run，resume_values 必须为空。返回 202 RunAccepted，指向 origin_run_id 为原 Run 的新执行；新 Run 使用原 Thread、新 Turn。相同幂等键返回同一次接受结果。

过期预览或不再保留的检查点返回 410；影响摘要不匹配、文件在接受/派发前变化、存在未核对效果或会话繁忙返回相应 409；版本变化为 412。派发前失败通过新 Run 的持久状态和诊断读回。原 Run 及其终态不变。完整边界见[历史重放](../implementation/replays.md)。

检查点分页返回新增 source_run_id、generation；recoverable 仅表示框架与配置兼容，不能替代接受时的会话状态、授权和副作用核对。Context 的 checkpoint_sources 只记录实际模型输入使用过的历史检查点。

## 固定与清空上下文补充

`getContextPins` / `setContextPins` 已接入。固定列表使用独立 ETag，单次请求最多 10000 个不重复的 message_ids；响应 requested_message_ids 表示原选择，message_ids 表示补齐工具组后的有效集合。分叉中被截断的旧固定组列入 excluded_message_ids。估算在本机完成，固定操作不会额外调用模型，也不回写过去 Context 的固定来源。

`clearContext` 仍校验最近实际 Context 的 ETag 和 expected_context_version。Context 版本在会话内单调分配，避免旧版本碰巧匹配另一次调用。响应 context.kind=projection 表示空的未来投影，source_context_id 指向被清空的实际记录；投影不作为实际模型调用保存。GET Context 只返回 kind=observed，新 epoch 尚未调用模型时仍返回 404。

clear 之后接受的 Turn 使用新 epoch；已经接受的活动或排队 Run 保留原配置。原 Run 之后生成的工具结果与助手消息继续写入原 epoch，不会混进新任务。原始消息、记忆和历史固定集合均保留。参见[上下文控制](../implementation/context-controls.md)。


## 索引重建管理

### `rebuildMemoryIndex`

`POST /api/v1/memory-index-jobs`

接受 [IndexRebuild](api-models.md#indexrebuild)，要求 Idempotency-Key；202 返回 JobAccepted 和 Location。index_name 为 memory_keyword 或 memory_semantic，scope 默认 user；workspace 必须提供 workspace_id。语义任务冻结当前 embedding Provider，未配置则 503；关键词任务不调用模型。

### `listMemoryIndexJobs`

`GET /api/v1/memory-index-jobs`

返回 JobPage，支持 index_name/status 过滤，以及 limit/cursor/snapshot_cursor 固定分页。当前进度从 GET /jobs/{id} 的 index_rebuild_progress 诊断读取；完成结果为 IndexRebuildJobResult。服务级 job.status 事件用于通知重新读取，不依赖客户端持续连接。

### `cancelMemoryIndexJob`

`POST /api/v1/memory-index-jobs/{job_id}/cancel`

正文 [IndexRebuildCancel](api-models.md#indexrebuildcancel) 的 expected_version 必须与 Job 的 If-Match 一致，同时要求 Idempotency-Key。200 返回 Job；终态保持真实状态，运行中/排队任务先持久取消再停止 worker。其他类型 Job 返回 404，旧版本 412，缺少版本 428，正文版本不一致 422，需要核对的中断状态为 409。

取消保留已生成缓存，在途 embedding 用量可能未知；被取消任务不通过 resume 复活。失败任务仍使用已有 POST /jobs/{id}/resume，复用同一来源集合及已确认写入。详细边界见[索引重建与恢复](../implementation/index-rebuild.md)。

ModelScopeChatEndpoint（I07m3k）沿用既有 Provider/Run/Context 接口及 openai_chat，须先安装固定 SDK 环境；发行包名与导入/版本约束见 [ModelScope 接入](../implementation/modelscope-sdk.md)。

1Claw（I07m2d）要求 `shroud.agent_id` 和 `shroud.upstream_provider`；credential_ref 为网关 Agent API Key，禁止非空 sdk_runtime_ref。Agent/上游改变参与项目激活摘要和冻结目标复核，调用细节见 [Shroud 接入](../implementation/shroud-provider.md)。

ChatInterfaze（I07m3l）沿用既有 openai_chat、SDK 引用和 Run/Context 接口，公开边带与安装范围见 [Interfaze 接入](../implementation/interfaze-sdk.md)。

I07m3r：AI21 通过已有 openai_chat、SDK 引用与 Provider API 接入；路径/字段不变，实际能力及发现限制见[说明](../implementation/ai21-sdk.md)。

I07m3s：Pipeshift 通过已有 openai_chat、SDK 引用与 Provider API 接入；路径/字段不变，实际能力及发现限制见[说明](../implementation/pipeshift-sdk.md)。

I07m2e：Cloudflare Workers AI 通过已有 openai_chat、SDK 引用与 Provider API 接入；路径/字段不变，实际能力及发现限制见[说明](../implementation/cloudflare-sdk.md)。

I07h2：Cloudflare 的 discoverModels 现在返回 202 并执行官方账号级模型搜索；读取/分页/缓存沿用原契约，见[说明](../implementation/cloudflare-discovery.md)。

I07m3t：DigitalOcean Gradient 通过已有 openai_chat、SDK 引用与 Provider API 接入；路径/字段不变，实际能力及发现限制见[说明](../implementation/gradient-sdk.md)。


2026-09-15 I07m3u：AlephantAI 原生 SDK、42 包 Windows 完整锁已安装；15 项原生/HTTP 场景和 22 项目录/契约回归通过。目录 62 available / 21 pending、49 SDK、65 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-15 I07m3v：KServe 与 Parallel 原生接入。30 项原生/HTTP、32 项参数/来源/版本和 22 项目录契约回归通过。 目录 64 available / 19 pending、51 SDK、67 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-15 I07m3w：PredictionGuard 原生参数与完整流式接入。32 项原生/HTTP/参数/用量/版本场景和 24 项目录与共享适配回归通过。 目录 65 available / 18 pending、52 SDK、68 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-15 I07m3x：Xinference 远端原生客户端接入。31 项原生/HTTP/参数/版本场景和 22 项目录契约回归通过。 目录 66 available / 17 pending、53 SDK、69 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3y：Diffbot RAG Chat 原生接入。31 项原生/HTTP/参数/用量/版本场景和 22 项目录契约回归通过。 目录 67 available / 16 pending、54 SDK、70 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3z：SeekrFlow 原生请求与模型列表。31 项原生/HTTP/参数/版本、5 项专用列表和 33 项模型发现/目录契约回归通过。 目录 68 available / 15 pending、55 SDK、71 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3aa：Azure AI 当前原生类接入。35 项原生/HTTP/参数/版本/结构化流场景和 22 项目录契约回归通过。 目录 69 available / 14 pending、56 SDK、72 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3ab：Databricks 明确端点原生接入。33 项原生/HTTP/参数/版本/工作区隔离场景和 22 项目录契约回归通过。 目录 70 available / 13 pending、57 SDK、73 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3ac：Abso 明确双模型路由。24 项原生/HTTP/路由/用量/版本场景及 22 项目录契约回归通过。 目录 71 available / 12 pending、58 SDK、74 条目/协议组合；API rc.57 新增 AbsoOptions；151 操作/113 路径不变，306 Schema。


2026-09-16 I07m3ad：Contextual 原生 Generate 接入。18 项原生/HTTP/版本/自定义端点场景及 22 项目录契约回归通过。 目录 72 available / 11 pending、59 SDK、75 条目/协议组合；API rc.58 新增 contextual_generate；151 操作/113 路径/306 Schema 不变。


2026-09-16 I07m3ae：RunPod 原生队列端点接入。27 项原生/HTTP/版本/任务边界场景及 22 项目录契约回归通过。 目录 73 available / 10 pending、60 SDK、76 条目/协议组合；API rc.59 新增 runpod_jobs；151 操作/113 路径/306 Schema 不变。


2026-09-16 I07m3af：Kinetica 原生 SQLAssist 接入。11 项原生/HTTP/版本场景、14 项协议/错误回归及 22 项目录契约回归通过。 目录 74 available / 9 pending、61 SDK、77 条目/协议组合；API rc.60 新增 kinetica_sql；151 操作/113 路径/306 Schema 不变。


2026-09-16 I07m3ag：Vertex Gemini/Anthropic 明确云目标接入。22 项原生场景、19 项 HTTP/协议/错误/版本回归及 22 项目录契约回归通过。 目录 76 available / 7 pending、63 SDK、79 条目/协议组合；API rc.61 新增 VertexOptions 和两个协议；151 操作/113 路径不变，307 Schema。


2026-09-16 I07m3ah：Bedrock 原生 Converse 接入。17 项原生/错误场景、5 项 HTTP/协议/版本回归及 22 项目录契约回归通过。 目录 77 available / 6 pending、64 SDK、80 条目/协议组合；API rc.62 新增 BedrockOptions 和协议；151 操作/113 路径不变，308 Schema。


2026-09-16 I07m3ai：Watsonx 原生接入与 IAM 认证。14 项原生/错误/分页场景、8 项 IAM 场景、10 项配置/API 场景及 22 项目录契约回归通过。 目录 78 available / 5 pending、65 SDK、81 条目/协议组合；API rc.63 新增 WatsonxOptions 和协议；151 操作/113 路径不变，309 Schema。


2026-09-16 I07m3aj：OCI 原生推理与独立签名。18 项原生/签名/错误/Schema 场景、8 项配置/API 场景及 22 项目录契约回归通过。 目录 80 available / 3 pending、67 SDK、83 条目/协议组合；API rc.64 新增 OCIOptions 和两种协议；151 操作/113 路径不变，310 Schema。


2026-09-16 I07m3ak：Apple 本机模型与外部工具执行桥接。9 项适配层场景、5 项配置/平台场景及 22 项目录契约回归通过；Mac 原生运行待用户实机验收。 目录 81 available / 2 pending、68 SDK、84 条目/协议组合；API rc.65 新增本机协议与 URI；151 操作/113 路径/310 Schema 不变。


2026-09-16 I07m3al：Kalibr 与 SpendGuard 包装型 Provider。5 项 Kalibr 原生场景、4 项已安装 SpendGuard SDK/Sidecar 方法替身场景、5 项冻结解析场景、3 项 HTTP 场景及 22 项目录契约回归通过。 目录 83 available / 0 pending、70 SDK、86 条目/协议组合；API rc.66 新增包装选项和两种协议；151 操作/113 路径不变，312 Schema。


2026-09-16 I07m3am：原生云身份获取与刷新完成；50 项针对性验证通过。API rc.67，151 操作/113 路径/313 Schema；83 项目录接入不变。真实账号与托管环境验收交由用户执行，最终完整回归和发布包检查继续。


2026-09-16 CE01：Context.diagnostics 的 context_token_estimate 新增 system_tokens、conversation_tokens、tool_names、tools_parameter_present 与 accounting_scope。均为本地观察估算，Provider 用量单独读取；详见[统计口径](../implementation/coding-context.md)。


2026-09-16 CE03：Context.diagnostics 可包含 project_brief（实际注入快照、清单字节摘要、block_digest）和 project_brief_omitted（预算/权限/依赖省略）。原路径/Schema 不变，详见[简报边界](../implementation/coding-context.md)。


2026-09-16 CE04：新安装服务的 GET skills 默认包含五个只读 builtin 开发 Skill。enabled 可修改，definition 不可原地修改；用户/项目同名定义按既有优先级覆盖。目录客户端按 ID/名称定位，不依赖旧的空列表或顺序假设。


### `deleteWorkspace`

`DELETE /api/v1/workspaces/{workspace_id}`：逻辑删除工作区并级联逻辑删除所属会话，不删除原始项目目录。

必须提供最新强 ETag 的 `If-Match` 和稳定 `Idempotency-Key`；无请求正文。成功返回 `204`，无正文。相同请求重试返回原结果。活动 Run/Job、未知 Operation、存活进程或 MCP 连接返回 `409` 和阻塞资源清单；版本过期为 `412`，缺少版本为 `428`，资源不存在为 `404`。删除后可以重新登记相同路径并获得新 ID。

### `deleteSession`

`DELETE /api/v1/sessions/{session_id}`：立即隐藏会话，并提交物理清理任务。

必须提供 `If-Match` 和 `Idempotency-Key`；无正文。返回 `202 JobAccepted`，Location 指向 `GET /api/v1/jobs/{job_id}`。Job.kind 为 `session_delete`，成功结果为 [SessionDeleteJobResult](api-models.md#sessiondeletejobresult)。共享消息版本、附件和快照保留；原目录不删除。前置错误与 deleteWorkspace 相同。

工作区级联删除的会话仍可提交这个 DELETE：先从 `GET /api/v1/sessions?deleted=true` 获取当前 version。已有清理 Job 时返回 `409` 和 job_id；失败可用既有 Job resume 接口继续，不另建删除任务。删除资源普通入口返回 `404`，维护列表保留必要元数据。删除会使已有服务分页游标失效，需重新列举；相关旧创建幂等请求返回 `410`。完整边界见[生命周期说明](../implementation/resource-lifecycle.md)。

### getWorkspaceAvailability

`GET /api/v1/workspaces/{workspace_id}/availability`

200返回WorkspaceAvailability，区分available、missing、inaccessible、changed、unknown。状态在CoreService主机检查，Cache-Control为no-store；历史读取不因物理目录失效而失效。未知或已逻辑删除的工作区返回404。

### reassociateWorkspace

`POST /api/v1/workspaces/{workspace_id}/reassociate`

请求WorkspaceReassociate，必须提交If-Match与Idempotency-Key；成功200返回更新后的Workspace及ETag。版本冲突412，活动任务／未知副作用／重复目录409，不可访问的新路径422，服务存储边界403。重新关联不搬动文件；详见[完整语义](../implementation/workspace-availability.md)。
