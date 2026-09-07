# ZeekAgent CoreService V1 API 参考

[返回文档总索引](../README.md)

> 接口规范版本：1.0.0-rc.13；日期：2026-09-06。状态：完整设计规范；实际已实现范围见实施记录，运行时另行导出 OpenAPI。
> 本文依据已确认的 D01–D68 和运行/存储契约展开；不代表业务实现或端到端验收已完成。

本规范定义 **146 个操作、109 个路径、284 个数据模型**。OpenAPI 采用 3.1.0，以便使用 JSON Schema 2020-12 的联合类型和条件约束，并兼顾工具兼容性。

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

本次补全了现有行为必需的读回和恢复入口：单消息/单授权/安装计划/工作流版本读取、显式模型发现、OAuth 回调和未知副作用的证据核对。它们用于闭合既有能力，不增加新的 Agent 功能。YAML 中的旧字段 `type` 等只在配置导入边界映射；公共工作流 MCP 类型统一为 `mcp_tool`。

## 2. 请求、版本与幂等

普通请求使用 `Content-Type: application/json`，上传使用 `multipart/form-data`。字段采用英文 `snake_case`，时间为 UTC RFC 3339，ID 与游标均不透明。不得把资源 ID 当成本地路径。

| 请求头 | 规则 |
|---|---|
| `If-Match` | 修改版本化资源时必填，格式如 `"3"`，与资源响应 `ETag` 一致；缺失 428，过期 412 |
| `Idempotency-Key` | 产生执行或持久副作用的 POST 必填；客户端为一次逻辑动作生成并在重试中复用 |
| `Last-Event-ID` | SSE 重连游标；与 query `after` 同时给出时必须相同 |
| `Range` | 产物下载支持一个字节区间，如 `bytes=0-1023`；不支持的区间返回 416 |

幂等键唯一域为 `(method, normalized_path, key)`，另存请求体和影响语义的请求头哈希；同键同输入返回原结果，同键异输入返回 409。校验类 POST 不要求幂等键。命令入口也遵循被映射操作的并发和权限规则，不是绕过路径。

正文中的 `expected_version` 通常与对应资源 ETag 相同。审批例外：正文检查 `Approval.request_version`，If-Match 检查资源 `version`，二者分别比较，不能把版本变化后的旧批准套到新操作。Context/Pin/Breakpoint 操作分别比较自己的版本，不能直接使用父 Session 的版本。

请求对象拒绝未声明字段；工具参数、元数据、JSON Schema 与工作流输入等明确声明的动态对象除外。PATCH 顶层省略表示不变，nullable 字段的 null 表示清空，列表整体替换。若传入完整 `definition`，它替换该来源的整份定义；需要继承时先读取当前定义并按配置规则生成完整新定义。

GET 是读取；唯一协议例外是携带已校验单次 state 的 OAuth 回调。模型列表 GET 只读缓存/声明，远程刷新使用显式 POST。

## 3. 返回、分页与错误

同步创建返回 201；异步执行返回 202、稳定 Run/Job/Process ID 和 `Location`；同步删除返回 204 无正文。202 仅表示已接受，完成结果通过资源 GET、Job.result 或 SSE 查询。HTTP 断开不取消任务。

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/health` | [getHealth](#gethealth) |
| `GET` | `/capabilities` | [getCapabilities](#getcapabilities) |
| `GET` | `/service/settings` | [getServiceSettings](#getservicesettings) |
| `PATCH` | `/service/settings` | [patchServiceSettings](#patchservicesettings) |

### `getHealth`

`GET /api/v1/health` — Read service health

Read service health.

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

`GET /api/v1/capabilities` — Read protocol and execution capabilities

Read protocol and execution capabilities.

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

`GET /api/v1/service/settings` — Read effective service settings

Read effective service settings.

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

`PATCH /api/v1/service/settings` — Update service settings

Update service settings. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/workspaces` | [listWorkspaces](#listworkspaces) |
| `POST` | `/workspaces` | [createWorkspace](#createworkspace) |
| `GET` | `/workspaces/{workspace_id}` | [getWorkspace](#getworkspace) |
| `PATCH` | `/workspaces/{workspace_id}` | [patchWorkspace](#patchworkspace) |
| `GET` | `/workspaces/{workspace_id}/configuration` | [getWorkspaceConfiguration](#getworkspaceconfiguration) |
| `PATCH` | `/workspaces/{workspace_id}/configuration` | [patchWorkspaceConfiguration](#patchworkspaceconfiguration) |
| `POST` | `/workspaces/{workspace_id}/imports` | [importWorkspace](#importworkspace) |
| `POST` | `/workspaces/{workspace_id}/exports` | [exportWorkspace](#exportworkspace) |

### `listWorkspaces`

`GET /api/v1/workspaces` — List registered workspaces

List registered workspaces.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/workspaces` — Register a workspace

Registers an existing local directory. Does not initialize Git or modify project files. Canonical aliases return a conflict with the existing workspace ID. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/workspaces/{workspace_id}` — Read a workspace

Read a workspace.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | path | 是 | [Id](api-models.md#id) | Opaque workspace id. |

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

`PATCH /api/v1/workspaces/{workspace_id}` — Update workspace metadata

Update workspace metadata. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | path | 是 | [Id](api-models.md#id) | Opaque workspace id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`GET /api/v1/workspaces/{workspace_id}/configuration` — Read resolved workspace configuration

Read resolved workspace configuration.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | path | 是 | [Id](api-models.md#id) | Opaque workspace id. |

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

`PATCH /api/v1/workspaces/{workspace_id}/configuration` — Update workspace configuration

Writes the workspace configuration layer. Missing fields inherit; nullable fields clear; lists replace. Authorization revocation remains effective immediately. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | path | 是 | [Id](api-models.md#id) | Opaque workspace id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`POST /api/v1/workspaces/{workspace_id}/imports` — Import portable workspace data

Import portable workspace data. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | path | 是 | [Id](api-models.md#id) | Opaque workspace id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/workspaces/{workspace_id}/exports` — Export portable workspace data

Exports selected business data and configuration. Excludes credentials, provider secret values, checkpoint internals and raw working-copy files unless represented by selected artifacts. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | path | 是 | [Id](api-models.md#id) | Opaque workspace id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/sessions` | [listSessions](#listsessions) |
| `POST` | `/sessions` | [createSession](#createsession) |
| `GET` | `/sessions/{session_id}` | [getSession](#getsession) |
| `PATCH` | `/sessions/{session_id}` | [patchSession](#patchsession) |
| `GET` | `/sessions/{session_id}/tree` | [getSessionTree](#getsessiontree) |
| `POST` | `/sessions/{session_id}/fork-previews` | [previewFork](#previewfork) |
| `POST` | `/sessions/{session_id}/forks` | [createFork](#createfork) |
| `GET` | `/sessions/{session_id}/checkpoints` | [listCheckpoints](#listcheckpoints) |

### `listSessions`

`GET /api/v1/sessions` — List sessions

List sessions.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |
| `archived` | query | 否 | boolean | Filter by archived. |
| `parent_session_id` | query | 否 | [Id](api-models.md#id) | Filter by parent session id. |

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

### `createSession`

`POST /api/v1/sessions` — Create a session

workspace_id=null creates workspace-free chat. Workspace sessions, including Plan, atomically allocate a preparing WorkingCopy and a background working_copy Job. The baseline reflects stable capture time, not HTTP acceptance time. Read the copy job_id, captured_at and diagnostics; later runs wait for ready. Failed preparation keeps the session and supports explicit Job resume. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

**请求正文**：`application/json` → [SessionCreate](api-models.md#sessioncreate)

```json
{"workspace_id":null,"execution_mode":"trusted_local","title":"New session","mode":"build"}
```

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 201 | `application/json` [Session](api-models.md#session) | `X-Request-ID`, `Location`, `ETag` |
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

`GET /api/v1/sessions/{session_id}` — Read a session

Read a session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |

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

### `patchSession`

`PATCH /api/v1/sessions/{session_id}` — Update session defaults or archive state

Mode and model changes affect the next turn. Archiving does not delete messages or implicitly cancel the active run. Plan cannot silently become Build. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`GET /api/v1/sessions/{session_id}/tree` — Read the session tree

Read the session tree.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |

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

`POST /api/v1/sessions/{session_id}/fork-previews` — Preview a message-boundary fork

Preview a message-boundary fork. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/sessions/{session_id}/forks` — Create an isolated message fork

Binds an unexpired preview, exact history digest and explicitly selected file snapshot. Open tool groups are omitted only from the new model input projection; original history remains. Does not clone active tools, approvals or pending writes. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/sessions/{session_id}/checkpoints` — List retained recovery checkpoints

List retained recovery checkpoints.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/sessions/{session_id}/messages` | [listMessages](#listmessages) |
| `GET` | `/messages/{message_id}` | [getMessage](#getmessage) |
| `GET` | `/messages/search` | [searchMessages](#searchmessages) |

### `listMessages`

`GET /api/v1/sessions/{session_id}/messages` — List session messages

List session messages.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `role` | query | 否 | `user / assistant / tool / system` | Filter by role. |
| `invocation_id` | query | 否 | [Id](api-models.md#id) | Filter by invocation id. |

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

`GET /api/v1/messages/{message_id}` — Read one stored message

Read one stored message.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `message_id` | path | 是 | [Id](api-models.md#id) | Opaque message id. |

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

`GET /api/v1/messages/search` — Search persisted messages

Search persisted messages.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `query` | query | 是 | string | Filter by query. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |
| `session_id` | query | 否 | [Id](api-models.md#id) | Filter by session id. |
| `role` | query | 否 | `user / assistant / tool / system` | Filter by role. |
| `agent_name` | query | 否 | string | Filter by agent name. |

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

| Method | Path | operationId |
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

`GET /api/v1/sessions/{session_id}/turns` — List session turns

List session turns.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/sessions/{session_id}/turns` — Submit a new user turn

Creates a turn and queued run. busy_action=queue queues behind the run holding the session slot; reject returns 409. This operation never acts as steering. Mentioned agents are mandatory unless permission validation rejects the request. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/turns/{turn_id}` — Read a turn

Read a turn.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `turn_id` | path | 是 | [Id](api-models.md#id) | Opaque turn id. |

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

`GET /api/v1/turns/{turn_id}/runs` — List executions of a turn

List executions of a turn.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `turn_id` | path | 是 | [Id](api-models.md#id) | Opaque turn id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/turns/{turn_id}/runs` — Explicitly retry a terminal execution

Creates a new run linked to retry_of_run_id. Requires the referenced run to be terminal. Does not clone graph execution state or automatically repeat uncertain external effects. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `turn_id` | path | 是 | [Id](api-models.md#id) | Opaque turn id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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
| `run_id` | path | 是 | 所属 Run |
| `limit` | query | 否 | 1–200，默认 50；固定视图后沿用首批页大小 |
| `cursor` | query | 否 | 下一页游标 |
| `snapshot_cursor` | query | 否 | 已捕获列表快照 |

200 返回 [RunQuestionPage](api-models.md#runquestionpage)。Run 不存在返回 404；过滤范围不符返回 400；列表快照过期返回 410。RunSnapshot 的 questions 续页链接绑定捕获时的视图，不能改为实时查询后拼接。

### `listRunInputs`

`GET /api/v1/runs/{run_id}/inputs` — 读取已接受输入及应用状态（D38）

返回 pending、applied、rejected、superseded 的完整 RunInput；只读查询不再次应用输入。原 POST 提交行为保持不变。

| 参数 | 位置 | 必填 | 说明 |
|---|---|---|---|
| `run_id` | path | 是 | 所属 Run |
| `limit` | query | 否 | 1–200，默认 50；固定视图后沿用首批页大小 |
| `cursor` | query | 否 | 下一页游标 |
| `snapshot_cursor` | query | 否 | 已捕获列表快照 |

200 返回 [RunInputPage](api-models.md#runinputpage)。Run 不存在返回 404；过滤范围不符返回 400；列表快照过期返回 410。RunSnapshot 的 inputs 首批、续页与业务事件游标属于同一视图。

### `getRun`

`GET /api/v1/runs/{run_id}` — Read a run

Read a run.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |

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

`GET /api/v1/runs/{run_id}/attempts` — List actual execution attempts

List actual execution attempts.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/runs/{run_id}/inputs` — Submit steering or requested input

Persists a pending input. Steering becomes effective only at a safe boundary and then advances generation. answer requires question_id. Late work from an older generation remains auditable but cannot drive new dispatch. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/runs/{run_id}/cancel` — Cancel a run

Enters cancelling and stops dispatch before process-tree cleanup. Unknown external results enter recovery_required. Cancellation cannot roll back remote writes. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/runs/{run_id}/resume-previews` — Preview historical checkpoint replay

Preview historical checkpoint replay. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/runs/{run_id}/resume` — Continue or replay a retained checkpoint

continue keeps a nonterminal run ID and starts a new attempt. replay creates a linked run on the original thread and requires preview_id plus impact_digest. Only retained compatible checkpoints from that execution line are accepted; unknown effects must be reconciled first. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/runs/{run_id}/invocations` — List agent and workflow invocations

List agent and workflow invocations.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`GET /api/v1/invocations/{invocation_id}` — Read an invocation

Read an invocation.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `invocation_id` | path | 是 | [Id](api-models.md#id) | Opaque invocation id. |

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

| Method | Path | operationId |
|---|---|---|
| `POST` | `/sessions/{session_id}/exports` | [exportSession](#exportsession) |
| `POST` | `/sessions/{session_id}/share-previews` | [previewShare](#previewshare) |
| `POST` | `/sessions/{session_id}/shares` | [createShare](#createshare) |

### `exportSession`

`POST /api/v1/sessions/{session_id}/exports` — Export a conversation

Export a conversation. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/sessions/{session_id}/share-previews` — Preview a Gist publication

Creates a local publication preview. Default visibility is public. No network publication occurs until createShare. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/sessions/{session_id}/shares` — Publish the approved Gist preview

发布接受时检查精确预览摘要、可见性、会话和有效期；同一预览只建立一个 Job。接受后排队到期或会话新增消息不改变发布内容。Job.result 包含实际 Gist URL 和可见性。未知结果需要核对及显式恢复，不盲目重发。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/runs/{run_id}/artifacts` | [listRunArtifacts](#listrunartifacts) |
| `POST` | `/artifacts` | [uploadArtifact](#uploadartifact) |
| `GET` | `/artifacts/{artifact_id}` | [getArtifact](#getartifact) |
| `GET` | `/artifacts/{artifact_id}/content` | [getArtifactContent](#getartifactcontent) |

### `listRunArtifacts`

`GET /api/v1/runs/{run_id}/artifacts` — List run artifacts

List run artifacts.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/artifacts` — Upload an input image text file or opaque import package

Multipart upload. Message inputs accept supported text/image MIME types; import purpose accepts opaque archives for the separate safe import pipeline. Upload is not document parsing or code execution. Server limits and content sniffing apply; too large returns 413. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/artifacts/{artifact_id}` — Read artifact metadata

Read artifact metadata.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `artifact_id` | path | 是 | [Id](api-models.md#id) | Opaque artifact id. |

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

`GET /api/v1/artifacts/{artifact_id}/content` — Download immutable artifact bytes

Downloads bytes with the stored MIME type, digest, length and attachment filename. Supports a single byte range; invalid or unsupported ranges return 416. No filesystem path is accepted.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `artifact_id` | path | 是 | [Id](api-models.md#id) | Opaque artifact id. |
| `Range` | header | 否 | string | One bytes range; multiple ranges are not supported. |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `application/octet-stream` string (binary) | `X-Request-ID`, `Content-Disposition`, `Content-Length`, `Accept-Ranges` |
| 400 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 403 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 404 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 409 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 410 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 422 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 429 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 500 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |
| 503 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID`, `Retry-After` |
| 206 | `application/octet-stream` string (binary) | `Content-Range`, `Content-Length` |
| 416 | `application/json` [ErrorResponse](api-models.md#errorresponse) | `X-Request-ID` |

## 副作用核对

| Method | Path | operationId |
|---|---|---|
| `GET` | `/runs/{run_id}/operations` | [listRunOperations](#listrunoperations) |
| `GET` | `/operations/{operation_id}` | [getOperation](#getoperation) |
| `POST` | `/operations/{operation_id}/resolutions` | [resolveOperation](#resolveoperation) |

### `listRunOperations`

`GET /api/v1/runs/{run_id}/operations` — List side-effect records

List side-effect records.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`GET /api/v1/operations/{operation_id}` — Read a side-effect record

Read a side-effect record.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `operation_id` | path | 是 | [Id](api-models.md#id) | Opaque operation id. |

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

`POST /api/v1/operations/{operation_id}/resolutions` — Record evidence for an uncertain operation

Accepts evidence for an unknown result. Does not re-execute the action or change a confirmed result. confirmed_not_executed only makes explicit recovery eligible; resume still checks current permissions. abort terminates recovery of this action. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `operation_id` | path | 是 | [Id](api-models.md#id) | Opaque operation id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/runs/{run_id}/processes` | [listRunProcesses](#listrunprocesses) |
| `GET` | `/processes/{process_id}` | [getProcess](#getprocess) |
| `POST` | `/processes/{process_id}/stop` | [stopProcess](#stopprocess) |

### `listRunProcesses`

`GET /api/v1/runs/{run_id}/processes` — List controlled run processes

List controlled run processes.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`GET /api/v1/processes/{process_id}` — Read a controlled process

Read a controlled process.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `process_id` | path | 是 | [Id](api-models.md#id) | Opaque process id. |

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

`POST /api/v1/processes/{process_id}/stop` — Stop a controlled process tree

Stops the verified executor identity, not an unverified reused PID. expected_generation may be null only for a job-owned process. No PTY or stdin input is exposed. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `process_id` | path | 是 | [Id](api-models.md#id) | Opaque process id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/runs/{run_id}/snapshot` | [getRunSnapshot](#getrunsnapshot) |
| `GET` | `/events` | [streamEvents](#streamevents) |

### `getRunSnapshot`

`GET /api/v1/runs/{run_id}/snapshot` — Read an atomic business snapshot

Returns one consistent business read snapshot, including durable questions and accepted inputs, and an event cursor. Oversized collections have snapshot-bound page links. Checkpoint state is separately confirmed, not part of the same database transaction.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |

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

`GET /api/v1/events` — Subscribe to durable SSE events

At most one of session_id and run_id may be supplied. With neither, subscribe to all local-service events. A nonempty Last-Event-ID takes precedence over after; an invalid selected cursor is rejected without fallback. Without a cursor, run subscriptions replay retained events; service and session subscriptions start at the current position. For service and session scope, establish the event stream before loading resources and history. An expired or mismatched-epoch cursor returns 410 before stream headers. After headers, transport failure closes the stream; reconnect using the last cursor. The wire is SSE text, one ServerEvent JSON object per data field.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | query | 否 | [Id](api-models.md#id) | Filter by session id. |
| `run_id` | query | 否 | [Id](api-models.md#id) | Filter by run id. |
| `after` | query | 否 | [Cursor](api-models.md#cursor) | Filter by after. |
| `Last-Event-ID` | header | 否 | [Cursor](api-models.md#cursor) | Opaque event cursor from the last received SSE id. |

**响应**

| 状态码 | 数据模型 | 响应头 |
|---|---|---|
| 200 | `text/event-stream` string | `X-Request-ID`, `Cache-Control` |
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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/approvals` | [listApprovals](#listapprovals) |
| `GET` | `/approvals/{approval_id}` | [getApproval](#getapproval) |
| `POST` | `/approvals/{approval_id}/decisions` | [decideApproval](#decideapproval) |
| `GET` | `/grants` | [listGrants](#listgrants) |
| `GET` | `/grants/{grant_id}` | [getGrant](#getgrant) |
| `DELETE` | `/grants/{grant_id}` | [revokeGrant](#revokegrant) |

### `listApprovals`

`GET /api/v1/approvals` — List action approvals

List action approvals.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `run_id` | query | 否 | [Id](api-models.md#id) | Filter by run id. |
| `job_id` | query | 否 | [Id](api-models.md#id) | Filter by job id. |
| `status` | query | 否 | `pending / approved / rejected / superseded / expired` | Filter by status. |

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

`GET /api/v1/approvals/{approval_id}` — Read an approval

Read an approval.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `approval_id` | path | 是 | [Id](api-models.md#id) | Opaque approval id. |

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

`POST /api/v1/approvals/{approval_id}/decisions` — Approve reject or edit an action

The first valid compare-and-set decision wins. High-risk actions require grant_scope=none. An edit creates a new digest and reevaluates permission; it never silently authorizes changed arguments. Body expected_version targets Approval.request_version, while If-Match independently checks Approval.version. These versions need not be equal. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `approval_id` | path | 是 | [Id](api-models.md#id) | Opaque approval id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/grants` — List reusable grants

List reusable grants.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `scope` | query | 否 | [Scope](api-models.md#scope) | Filter by scope. |
| `scope_id` | query | 否 | [Id](api-models.md#id) | Filter by scope id. |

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

`GET /api/v1/grants/{grant_id}` — Read a reusable grant

Read a reusable grant.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `grant_id` | path | 是 | [Id](api-models.md#id) | Opaque grant id. |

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

`DELETE /api/v1/grants/{grant_id}` — Revoke a reusable grant

Records revocation and retains audit history. Revocation affects future tool dispatch, including descendants that inherited the grant. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `grant_id` | path | 是 | [Id](api-models.md#id) | Opaque grant id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

| Method | Path | operationId |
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

`GET /api/v1/working-copies/{copy_id}` — Read a session working copy

Read a session working copy.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `copy_id` | path | 是 | [Id](api-models.md#id) | Opaque copy id. |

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

`GET /api/v1/working-copies/{copy_id}/changesets` — List working-copy change sets

List working-copy change sets.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `copy_id` | path | 是 | [Id](api-models.md#id) | Opaque copy id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/working-copies/{copy_id}/changesets` — Freeze a reviewable change set

创建空闲副本的持久采集 Job，预留期间阻止新 Run；完成后 JobResult 返回 changeset_id。默认使用累计基线，refresh_target_base=true 显式读取原目录当前状态作为新基线，不能同时传 base_snapshot_id。刷新不修改项目文件。 If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `copy_id` | path | 是 | [Id](api-models.md#id) | Opaque copy id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/changesets/{changeset_id}` — Read a change set

Read a change set.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | path | 是 | [Id](api-models.md#id) | Opaque changeset id. |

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

`GET /api/v1/changesets/{changeset_id}/files` — List file-level changes

List file-level changes.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | path | 是 | [Id](api-models.md#id) | Opaque changeset id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/changesets/{changeset_id}/decisions` — Accept or reject selected files

Accept or reject selected files. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | path | 是 | [Id](api-models.md#id) | Opaque changeset id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/changesets/{changeset_id}/apply` — Apply accepted changes to the original directory

校验冻结提案和完整 expected_target_states。该对象按相对路径索引；rename 同时声明旧路径状态与新路径 null。整批预检发现冲突时零写入，中途冲突停止余项；只有成功路径推进累计基线。 Only accepted files are eligible; rename is one unit. Per-file apply logs expose partial outcomes and conflicts. No automatic commit or push occurs. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `changeset_id` | path | 是 | [Id](api-models.md#id) | Opaque changeset id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/workspaces/{workspace_id}/git-operations` — Execute an explicit Git write operation

Targets an explicit repository and branch through the controlled service gateway. Commit and push require this explicit user action. Force push and other high-risk changes enter per-action approval. pull is both network and filesystem mutation. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workspace_id` | path | 是 | [Id](api-models.md#id) | Opaque workspace id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

**请求正文**：`application/json` → [GitOperationCreate](api-models.md#gitoperationcreate)

```json
{"action":"commit","target":"example","branch":"example","expected_head":"example","force":false,"message":"example","remote":"example"}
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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/agents` | [listAgents](#listagents) |
| `POST` | `/agents` | [createAgent](#createagent) |
| `GET` | `/agents/{agent_id}` | [getAgent](#getagent) |
| `PATCH` | `/agents/{agent_id}` | [patchAgent](#patchagent) |
| `DELETE` | `/agents/{agent_id}` | [deleteAgent](#deleteagent) |

### `listAgents`

`GET /api/v1/agents` — List agents

List agents.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |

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

`POST /api/v1/agents` — Create Agent

Creating or enabling external endpoints authorizes only their declared target and purpose; missing prerequisites are reported. Only writable source layers can be changed. Source fields are canonical API fields, not raw vendor constructor arguments. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/agents/{agent_id}` — Read Agent

Read Agent.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `agent_id` | path | 是 | [Id](api-models.md#id) | Opaque agent id. |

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

`PATCH /api/v1/agents/{agent_id}` — Update Agent

Omitted fields are unchanged. A supplied definition replaces that stored definition; lists replace rather than append. Active runs keep their configuration snapshot except immediate revocation and tool disable checks. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `agent_id` | path | 是 | [Id](api-models.md#id) | Opaque agent id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`DELETE /api/v1/agents/{agent_id}` — Remove Agent

Removes only the writable source definition. Referenced or built-in resources return a dependency or permission error; audit and immutable referenced versions remain. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `agent_id` | path | 是 | [Id](api-models.md#id) | Opaque agent id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/providers` | [listProviders](#listproviders) |
| `POST` | `/providers` | [createProvider](#createprovider) |
| `GET` | `/providers/{provider_id}` | [getProvider](#getprovider) |
| `PATCH` | `/providers/{provider_id}` | [patchProvider](#patchprovider) |
| `DELETE` | `/providers/{provider_id}` | [deleteProvider](#deleteprovider) |
| `GET` | `/providers/{provider_id}/models` | [listProviderModels](#listprovidermodels) |
| `POST` | `/providers/{provider_id}/models/discover` | [discoverProviderModels](#discoverprovidermodels) |
| `POST` | `/providers/{provider_id}/tests` | [testProvider](#testprovider) |

### `listProviders`

`GET /api/v1/providers` — List providers

List providers.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |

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

`POST /api/v1/providers` — Create Provider

Creating or enabling external endpoints authorizes only their declared target and purpose; missing prerequisites are reported. Only writable source layers can be changed. Source fields are canonical API fields, not raw vendor constructor arguments. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/providers/{provider_id}` — Read Provider

Read Provider.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | path | 是 | [Id](api-models.md#id) | Opaque provider id. |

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

`PATCH /api/v1/providers/{provider_id}` — Update Provider

Omitted fields are unchanged. A supplied definition replaces that stored definition; lists replace rather than append. Active runs keep their configuration snapshot except immediate revocation and tool disable checks. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | path | 是 | [Id](api-models.md#id) | Opaque provider id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`DELETE /api/v1/providers/{provider_id}` — Remove Provider

Removes only the writable source definition. Referenced or built-in resources return a dependency or permission error; audit and immutable referenced versions remain. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | path | 是 | [Id](api-models.md#id) | Opaque provider id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`GET /api/v1/providers/{provider_id}/models` — Read cached or declared model profiles

Read-only. Returns declared or cached discovery data. It does not trigger billable connection tests. Discovery refresh is an explicit models/discover action.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | path | 是 | [Id](api-models.md#id) | Opaque provider id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`POST /api/v1/providers/{provider_id}/models/discover` — Refresh remote model discovery

Refreshes provider-specific model discovery through the configured endpoint. Discovery failure does not remove manual model definitions. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | path | 是 | [Id](api-models.md#id) | Opaque provider id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/providers/{provider_id}/tests` — Run a minimal provider connection test

Run a minimal provider connection test. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `provider_id` | path | 是 | [Id](api-models.md#id) | Opaque provider id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/skills` | [listSkills](#listskills) |
| `POST` | `/skills` | [createSkill](#createskill) |
| `GET` | `/skills/{skill_id}` | [getSkill](#getskill) |
| `PATCH` | `/skills/{skill_id}` | [patchSkill](#patchskill) |
| `DELETE` | `/skills/{skill_id}` | [deleteSkill](#deleteskill) |
| `POST` | `/skills/validations` | [validateSkill](#validateskill) |
| `POST` | `/skills/import-plans` | [planSkillImport](#planskillimport) |

### `listSkills`

`GET /api/v1/skills` — List skills

List skills.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |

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

`POST /api/v1/skills` — Create Skill

Creating or enabling external endpoints authorizes only their declared target and purpose; missing prerequisites are reported. Only writable source layers can be changed. Source fields are canonical API fields, not raw vendor constructor arguments. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/skills/{skill_id}` — Read Skill

Read Skill.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `skill_id` | path | 是 | [Id](api-models.md#id) | Opaque skill id. |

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

`PATCH /api/v1/skills/{skill_id}` — Update Skill

Omitted fields are unchanged. A supplied definition replaces that stored definition; lists replace rather than append. Active runs keep their configuration snapshot except immediate revocation and tool disable checks. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `skill_id` | path | 是 | [Id](api-models.md#id) | Opaque skill id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`DELETE /api/v1/skills/{skill_id}` — Remove Skill

Removes only the writable source definition. Referenced or built-in resources return a dependency or permission error; audit and immutable referenced versions remain. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `skill_id` | path | 是 | [Id](api-models.md#id) | Opaque skill id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`POST /api/v1/skills/validations` — Validate a skill definition

Validate a skill definition.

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

`POST /api/v1/skills/import-plans` — Prepare a skill import plan

Prepare a skill import plan. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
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

`GET /api/v1/mcp-servers` — List mcp servers

List mcp servers.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |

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

`POST /api/v1/mcp-servers` — Create McpServer

Creating or enabling external endpoints authorizes only their declared target and purpose; missing prerequisites are reported. Only writable source layers can be changed. Source fields are canonical API fields, not raw vendor constructor arguments. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/mcp-servers/{server_id}` — Read McpServer

Read McpServer.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |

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

`PATCH /api/v1/mcp-servers/{server_id}` — Update McpServer

Omitted fields are unchanged. A supplied definition replaces that stored definition; lists replace rather than append. Active runs keep their configuration snapshot except immediate revocation and tool disable checks. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`DELETE /api/v1/mcp-servers/{server_id}` — Remove McpServer

Removes only the writable source definition. Referenced or built-in resources return a dependency or permission error; audit and immutable referenced versions remain. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`GET /api/v1/mcp-servers/{server_id}/connections` — List session-owned MCP connections

List session-owned MCP connections.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `session_id` | query | 否 | [Id](api-models.md#id) | Filter by session id. |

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

`POST /api/v1/mcp-servers/{server_id}/connections` — Connect a server for a session

Creates a managed connection resource before asynchronous discovery. stdio startup and network access must pass configured purpose and execution policy. Newly discovered tools remain unusable until catalog confirmation and per-tool enablement. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`DELETE /api/v1/mcp-servers/{server_id}/connections` — Close a session-owned MCP connection

If-Match refers to the connection selected by server_id and session_id. Closes its process/client context only; no global or other-session connection is closed. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `session_id` | query | 是 | [Id](api-models.md#id) | Filter by session id. |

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

`GET /api/v1/mcp-servers/{server_id}/tools` — List discovered MCP tools

List discovered MCP tools.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `session_id` | query | 否 | [Id](api-models.md#id) | Filter by session id. |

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

`PATCH /api/v1/mcp-tools/{tool_id}` — Update tool enablement for an exact catalog version

Enablement does not grant high-risk action permission. The exact catalog digest must be confirmed through its approval before first execution; changed schemas invalidate the prior catalog confirmation. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `tool_id` | path | 是 | [Id](api-models.md#id) | Opaque tool id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`POST /api/v1/mcp-servers/{server_id}/authorizations` — Start an outbound MCP OAuth transaction

Uses the configured OAuth library for discovery and PKCE. Returns a local transaction and browser authorization URL when available. This is outbound provider authorization, not CoreService client login. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `server_id` | path | 是 | [Id](api-models.md#id) | Opaque server id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/authorizations/{authorization_id}` — Read an outbound OAuth transaction

Read an outbound OAuth transaction.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `authorization_id` | path | 是 | [Id](api-models.md#id) | Opaque authorization id. |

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

`GET /api/v1/authorizations/{authorization_id}/callback` — Complete a validated outbound OAuth callback

Protocol callback exception to read-only GET semantics. Requires the exact single-use state and matching pending transaction; exactly one of code or error is required. Exchanges tokens server-side, never returns them or follows an arbitrary redirect. It is not a general client authentication endpoint.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `authorization_id` | path | 是 | [Id](api-models.md#id) | Opaque authorization id. |
| `state` | query | 是 | string | Filter by state. |
| `code` | query | 否 | string | Filter by code. |
| `error` | query | 否 | string | Filter by error. |
| `error_description` | query | 否 | string | Filter by error description. |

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

| Method | Path | operationId |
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

`GET /api/v1/workflows` — List workflows

List workflows.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |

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

`POST /api/v1/workflows` — Create Workflow

Creating or enabling external endpoints authorizes only their declared target and purpose; missing prerequisites are reported. Only writable source layers can be changed. Source fields are canonical API fields, not raw vendor constructor arguments. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/workflows/{workflow_id}` — Read Workflow

Read Workflow.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | path | 是 | [Id](api-models.md#id) | Opaque workflow id. |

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

`PATCH /api/v1/workflows/{workflow_id}` — Update Workflow

Omitted fields are unchanged. A supplied definition replaces that stored definition; lists replace rather than append. Active runs keep their configuration snapshot except immediate revocation and tool disable checks. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | path | 是 | [Id](api-models.md#id) | Opaque workflow id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`DELETE /api/v1/workflows/{workflow_id}` — Remove Workflow

Removes only the writable source definition. Referenced or built-in resources return a dependency or permission error; audit and immutable referenced versions remain. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | path | 是 | [Id](api-models.md#id) | Opaque workflow id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`GET /api/v1/workflows/{workflow_id}/versions` — List immutable workflow versions

List immutable workflow versions.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | path | 是 | [Id](api-models.md#id) | Opaque workflow id. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |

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

`GET /api/v1/workflows/{workflow_id}/versions/{version_id}` — Read an immutable workflow version

Read an immutable workflow version.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | path | 是 | [Id](api-models.md#id) | Opaque workflow id. |
| `version_id` | path | 是 | [Id](api-models.md#id) | Opaque version id. |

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

`POST /api/v1/workflows/{workflow_id}/versions` — Validate and save a new workflow version

Validate and save a new workflow version. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | path | 是 | [Id](api-models.md#id) | Opaque workflow id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/workflow-validations` — Validate a workflow source

Valid input returns a validation result. Invalid definitions return 422 with diagnostics. V1 types are agent, branch, approval, mcp_tool and subgraph. type=code always returns node_type_not_supported; YAML is never treated as executable host code.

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

`POST /api/v1/workflow-conversions` — Convert a conversation YAML or graph into a draft

YAML/graph format conversion returns 200. Conversation inference may return 202 with a persistent job and must not save or run the draft automatically. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/workflows/{workflow_id}/runs` — Run an exact workflow version

Run an exact workflow version. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `workflow_id` | path | 是 | [Id](api-models.md#id) | Opaque workflow id. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/memories` | [listMemories](#listmemories) |
| `POST` | `/memories` | [createMemory](#creatememory) |
| `GET` | `/memories/{memory_id}` | [getMemory](#getmemory) |
| `PATCH` | `/memories/{memory_id}` | [patchMemory](#patchmemory) |
| `DELETE` | `/memories/{memory_id}` | [deleteMemory](#deletememory) |
| `POST` | `/memory-search` | [searchMemories](#searchmemories) |
| `GET` | `/memory-extraction-jobs` | [listMemoryJobs](#listmemoryjobs) |

### `listMemories`

`GET /api/v1/memories` — List memories

List user memories when workspace_id is omitted; when provided, list only that workspace. User and workspace memory retrieval for context is handled separately.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |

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

`POST /api/v1/memories` — Create Memory

Creating or enabling external endpoints authorizes only their declared target and purpose; missing prerequisites are reported. Only writable source layers can be changed. Source fields are canonical API fields, not raw vendor constructor arguments. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/memories/{memory_id}` — Read Memory

Read Memory.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `memory_id` | path | 是 | [Id](api-models.md#id) | Opaque memory id. |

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

`PATCH /api/v1/memories/{memory_id}` — Update Memory

Omitted fields are unchanged. A supplied definition replaces that stored definition; lists replace rather than append. Active runs keep their configuration snapshot except immediate revocation and tool disable checks. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `memory_id` | path | 是 | [Id](api-models.md#id) | Opaque memory id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`DELETE /api/v1/memories/{memory_id}` — Remove Memory

Memory deletion persists a suppression for old extraction sources before removing the Store value and search projection. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `memory_id` | path | 是 | [Id](api-models.md#id) | Opaque memory id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`POST /api/v1/memory-search` — Search keyword or semantic memory

auto uses semantic search only when configured, otherwise keyword search. Explicit semantic without embeddings returns dependency_unavailable. Results are reread from Store and checked against current deletion suppressions. Workspace scope requires workspace_id.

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

`GET /api/v1/memory-extraction-jobs` — List asynchronous memory extraction jobs

List asynchronous memory extraction jobs.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `session_id` | query | 否 | [Id](api-models.md#id) | Filter by session id. |
| `status` | query | 否 | [JobStatus](api-models.md#jobstatus) | Filter by status. |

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

| Method | Path | operationId |
|---|---|---|
| `POST` | `/credentials` | [createCredential](#createcredential) |
| `GET` | `/credentials/{credential_id}` | [getCredential](#getcredential) |
| `DELETE` | `/credentials/{credential_id}` | [deleteCredential](#deletecredential) |

### `createCredential`

`POST /api/v1/credentials` — Store an encrypted secret or environment reference

system_keyring uses an OS-held master key and encrypted database values. env stores only the variable name. No application master password or plaintext fallback exists; sensitive input is never emitted in logs, events or responses. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/credentials/{credential_id}` — Read credential availability without its value

Read credential availability without its value.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `credential_id` | path | 是 | [Id](api-models.md#id) | Opaque credential id. |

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

`DELETE /api/v1/credentials/{credential_id}` — Revoke a credential reference

Revokes the selected credential. Removing env references does not alter the host environment. No secret value is returned. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `credential_id` | path | 是 | [Id](api-models.md#id) | Opaque credential id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/plugins` | [listPlugins](#listplugins) |
| `GET` | `/plugins/{plugin_id}` | [getPlugin](#getplugin) |
| `PATCH` | `/plugins/{plugin_id}` | [patchPlugin](#patchplugin) |
| `DELETE` | `/plugins/{plugin_id}` | [deletePlugin](#deleteplugin) |
| `POST` | `/plugins/import-plans` | [planPluginImport](#planpluginimport) |
| `GET` | `/installation-plans/{plan_id}` | [getInstallationPlan](#getinstallationplan) |
| `POST` | `/installation-plans/{plan_id}/execute` | [executeInstallationPlan](#executeinstallationplan) |

### `listPlugins`

`GET /api/v1/plugins` — List installed plugins

List installed plugins.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `workspace_id` | query | 否 | [Id](api-models.md#id) | Filter by workspace id. |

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

`GET /api/v1/plugins/{plugin_id}` — Read an installed plugin

Read an installed plugin.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plugin_id` | path | 是 | [Id](api-models.md#id) | Opaque plugin id. |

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

`PATCH /api/v1/plugins/{plugin_id}` — Enable or disable an installed plugin

Enable or disable an installed plugin. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plugin_id` | path | 是 | [Id](api-models.md#id) | Opaque plugin id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`DELETE /api/v1/plugins/{plugin_id}` — Deactivate and remove an unreferenced plugin

Requires no active dependent execution or reverse dependency. Removes the installation and schedules safe unreferenced artifact cleanup; shared environments are not blindly deleted. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plugin_id` | path | 是 | [Id](api-models.md#id) | Opaque plugin id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`POST /api/v1/plugins/import-plans` — Prepare a plugin installation plan

Prepare a plugin installation plan. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/installation-plans/{plan_id}` — Read an installation plan

Read an installation plan.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plan_id` | path | 是 | [Id](api-models.md#id) | Opaque plan id. |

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

`POST /api/v1/installation-plans/{plan_id}/execute` — Execute a confirmed installation plan

Requires an unexpired digest and all required plan approvals. Installs in an isolated environment or image, never in CoreService. Failed installation does not activate partial components. V1 workflows containing code nodes are rejected. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `plan_id` | path | 是 | [Id](api-models.md#id) | Opaque plan id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/runs/{run_id}/debug/state` | [getDebugState](#getdebugstate) |
| `GET` | `/runs/{run_id}/debug/breakpoints` | [getBreakpoints](#getbreakpoints) |
| `PUT` | `/runs/{run_id}/debug/breakpoints` | [setBreakpoints](#setbreakpoints) |
| `POST` | `/runs/{run_id}/debug/step` | [stepWorkflow](#stepworkflow) |
| `POST` | `/runs/{run_id}/debug/updates` | [updateDebugState](#updatedebugstate) |

### `getDebugState`

`GET /api/v1/runs/{run_id}/debug/state` — Inspect public workflow state

Inspect public workflow state.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `graph_path` | query | 否 | array<string> | Filter by graph path. |
| `checkpoint_id` | query | 否 | [Id](api-models.md#id) | Filter by checkpoint id. |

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

`GET /api/v1/runs/{run_id}/debug/breakpoints` — Read workflow breakpoints

Read workflow breakpoints.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |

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

`PUT /api/v1/runs/{run_id}/debug/breakpoints` — Replace workflow breakpoints

Replace workflow breakpoints. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`POST /api/v1/runs/{run_id}/debug/step` — Advance one graph super-step

Requires paused state and a confirmed checkpoint. Parallel nodes advance together in a super-step; this is not Python line stepping. Internal breakpoints are available only for declared debuggable subgraphs. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/runs/{run_id}/debug/updates` — Apply a typed state edit or failed-node replacement

Only declared editable fields may change. skip requires a replacement satisfying the target output schema. update_state creates a graph branch; it does not roll back files or clone threads. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `run_id` | path | 是 | [Id](api-models.md#id) | Opaque run id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/sessions/{session_id}/context` | [getSessionContext](#getsessioncontext) |
| `GET` | `/invocations/{invocation_id}/context` | [getInvocationContext](#getinvocationcontext) |
| `GET` | `/sessions/{session_id}/context/pins` | [getContextPins](#getcontextpins) |
| `PUT` | `/sessions/{session_id}/context/pins` | [setContextPins](#setcontextpins) |
| `POST` | `/sessions/{session_id}/context/compressions` | [compressContext](#compresscontext) |
| `POST` | `/sessions/{session_id}/context/clear` | [clearContext](#clearcontext) |

### `getSessionContext`

`GET /api/v1/sessions/{session_id}/context` — Read the effective session input context

读取当前 epoch 最近捕获的原生模型输入上下文；首次调用前返回 404，GET 不触发模型或 embedding。

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |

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

`GET /api/v1/invocations/{invocation_id}/context` — Read an invocation context projection

Read an invocation context projection.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `invocation_id` | path | 是 | [Id](api-models.md#id) | Opaque invocation id. |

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

`GET /api/v1/sessions/{session_id}/context/pins` — Read pinned message IDs

Read pinned message IDs.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |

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

`PUT /api/v1/sessions/{session_id}/context/pins` — Replace pinned message IDs

If-Match targets the pin-set version. Pins preserve valid tool groups. If pinned input exceeds the model budget, the run waits for input; pins are not silently dropped. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |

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

`POST /api/v1/sessions/{session_id}/context/compressions` — Preview or apply context compression

If-Match targets the effective context version. apply requires the matching preview and expected_context_version. Original stored history is retained. Preview may call the configured summarization model, so idempotency is required. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`POST /api/v1/sessions/{session_id}/context/clear` — Clear effective context without deleting history

If-Match targets the effective context version. Advances context_epoch now, or schedules the change for the next turn if a run is active. Does not erase memories or raw messages. If-Match must match the resource version; expected_version in the body must agree unless this is an approval request_version check, which is independent. The version target is the resource named by this operation, not automatically the parent session. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `session_id` | path | 是 | [Id](api-models.md#id) | Opaque session id. |
| `If-Match` | header | 是 | string | Strong resource ETag, for example "3". The target resource is documented on each operation. |
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/commands` | [listCommands](#listcommands) |
| `POST` | `/commands/execute` | [executeCommand](#executecommand) |
| `GET` | `/catalogs/{kind}` | [getCatalog](#getcatalog) |

### `listCommands`

`GET /api/v1/commands` — List built-in command metadata

List built-in command metadata.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `session_id` | query | 否 | [Id](api-models.md#id) | Filter by session id. |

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

`POST /api/v1/commands/execute` — Execute a built-in command

Equivalent to the typed resource action, never a permission bypass. Mutating commands require expected_version when their target action uses CAS. /fork and /export can return previews or jobs; /clear retains history. mode switching affects the next turn. Idempotency-Key is required. Same key and different semantic input returns 409.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `Idempotency-Key` | header | 是 | string | Stable key for one logical action. Reuse on retry with identical semantic input. |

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

`GET /api/v1/catalogs/{kind}` — Read completion candidates

Read completion candidates.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `kind` | path | 是 | `agents / models / skills / mcp / commands` | Opaque kind. |
| `limit` | query | 否 | integer | Filter by limit. |
| `cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by cursor. |
| `snapshot_cursor` | query | 否 | [Cursor](api-models.md#cursor) | Filter by snapshot cursor. |
| `query` | query | 否 | string | Filter by query. |
| `session_id` | query | 否 | [Id](api-models.md#id) | Filter by session id. |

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

| Method | Path | operationId |
|---|---|---|
| `GET` | `/jobs/{job_id}` | [getJob](#getjob) |
| `GET` | `/jobs/{job_id}/operations` | [listJobOperations](#listjoboperations) |
| `POST` | `/jobs/{job_id}/resume` | [resumeJob](#resumejob) |

### `getJob`

`GET /api/v1/jobs/{job_id}` — Read background job status and result

Read background job status and result.

**参数**

| 字段 | 位置 | 必填 | 类型 | 说明 |
|---|---|---|---|---|
| `job_id` | path | 是 | [Id](api-models.md#id) | Opaque job id. |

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
