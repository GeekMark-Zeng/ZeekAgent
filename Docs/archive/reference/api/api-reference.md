---
status: expired
reviewed: 2026-10-16
---

# CoreService API 使用参考

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

状态：当前契约。核对日期：2026-10-16。设计 OpenAPI 3.1.0 / API `1.0.0-rc.85`，163 个操作、123 条路径、340 个 Schema。完整请求体、响应、字段、枚举、参数与示例由[模块化 YAML](../../../reference/api/openapi/openapi.yaml)、[分发 JSON](../../../reference/api/openapi/openapi.json)及[数据模型参考](../../../reference/api/api-models.md)提供；实际服务另在 `/openapi.json` 导出已实现接口。

本页集中描述公共使用和恢复规则，[唯一操作目录](../../../reference/api/operations.md)与[字段参考](../../../reference/api/api-models.md)由当前机器契约生成。历史版本新增项、旧字段和候选发布证据请从变更记录阅读，不视为当前可调用接口；已知事件载荷差异见[SSE 参考](../../../reference/api/api-events.md)。

## 接入与服务边界

统一前缀 `/api/v1`；默认本机地址为 `http://127.0.0.1:8765`，客户端采用实际配置的端口。V1 无客户端登录、Bearer token 或配对凭证，仍限制回环地址、Host 与浏览器 Origin。Provider/MCP/GitHub 凭据是外部系统凭据，不是本机 API 认证。

GET 读取本地资源和缓存；模型发现、探测、执行、导出等需要显式 POST。OAuth 的单次 state 回调是明确的 GET 协议例外。文本/图片输入、五类声明式工作流和受控 Agent 工具属于当前范围；无 PTY/stdin、代码工作流节点或绕过授权的任意 Shell REST 接口。

## 请求、版本与幂等

普通 JSON 使用英文 `snake_case`，时间为 UTC RFC 3339；资源 ID 和游标是不透明标识，不能当路径。上传使用 multipart。严格模型拒绝未知字段，明确声明的动态 JSON/Schema 对象除外。

| 请求头 | 规则 |
|---|---|
| `If-Match` | 修改版本化资源时读取其 `ETag` 并原样提交；缺失 428，过期 412 |
| `Idempotency-Key` | 产生执行/持久效果的 POST 按契约必填；一次逻辑动作的重试复用同一键和内容 |
| `Last-Event-ID` | SSE 重连游标；非空值优先于查询参数 `after`，失效不静默回退 |
| `Range` | 产物支持一个字节区间，不支持的区间返回 416 |

幂等身份包括方法、规范化路径、键以及请求体/影响语义的请求头哈希。同键同输入返回原接受结果，同键异输入返回 409；新键表示新动作，不能用新键盲目重试结果未知的外部写入。

审批的 `expected_version` 检查 `Approval.request_version`，`If-Match` 检查资源自身 `version`。Context 和 Breakpoint 同样比较自己的版本，不使用父 Session 版本。PATCH 省略表示不变，允许空值的字段传 null 表示清空，列表整项替换；Provider 的完整 `definition` 替换整份来源定义。

## 响应、分页与错误

201 为同步创建，202 为已接受异步动作，204 为无正文删除。202 不等于成功，后续通过稳定 Run/Job/Process ID、`Location`、GET 和 SSE 查询。断开 HTTP/SSE 不取消任务。

响应包含 `X-Request-ID`，错误体 `request_id` 与其对应。列表一般默认 50、最大 200，返回 `items,next_cursor,snapshot_cursor`；具体接口以 Schema 为准，异步任务消息采用独立整数游标。游标绑定过滤/排序/分页视图，过期返回 410。

```json
{"error":{"code":"version_conflict","message":"The resource version changed.","retryable":false,"request_id":"req_01","details":{"expected_version":3,"current_version":4}}}
```

| HTTP | 含义 |
|---|---|
| 400 / 422 | 请求组合或字段/业务 Schema 不合法 |
| 403 | 本机访问或权限拒绝，与外部 Provider 认证失败区分 |
| 404 / 405 | 资源不存在 / 方法不支持，405 保留 `Allow` |
| 409 | 任务占用、代次/幂等/内容冲突或未知效果未核对 |
| 410 | 事件、分页、预览或检查点已过期，须重新获取当前可用边界 |
| 412 / 428 | 版本冲突 / 缺少前置版本 |
| 413 / 415 / 416 | 大小、MIME 或下载区间错误 |
| 429 / 503 | 容量不足 / 依赖不可用，可能带 `Retry-After` |
| 500 | 非预期服务错误，以 request ID 关联排查 |

模型/工具异步失败记录在 Run/Job/Attempt，不会改写已经返回的 202。SSE 发头之后不混入 HTTP 错误体；错误事件或连接关闭应按游标和业务资源恢复。

## 首次调用与实时控制

1. 读取健康/能力，注册工作区或选择无工作区聊天，配置可用 Provider/凭据/具体模型。
2. `POST /api/v1/sessions` 以首条消息一次创建会话和首轮 Run，读取临时标题和后台标题任务；后续消息使用 `/sessions/{id}/turns`。
3. 根据 Run ID 获取快照、订阅 SSE，观察工具、上下文、调用、审批和用量。重连使用已确认的事件 ID，410 后获取一致快照再续订。
4. 新消息排队、`/inputs` 安全引导/回答和 `/cancel` 明确取消是不同动作。审批读取实际允许决定、摘要和版本，提交第一个有效 CAS 决定。

`/cancel` 是同一 Run、同一 generation 内的单向停止请求：请求体 `expected_version` 仍须与 `If-Match` 一致，但允许页面版本落后于后台计时／进度更新；未来版本和不同 generation 仍拒绝。停止接受后先阻止后续派发、取消模型流并停止进程，再完成原子写入及必要的结果记录，因此「正在停止」不等于可以跳过清理直接宣布完成。用户答复被应用时发布正常用户消息事件，问题及答复仍可由持久集合和历史读取。
5. 工作区文件直接修改，ChangeSet 只用于快照比较与差异；没有审核后应用旧副本到项目目录的步骤。Git 提交/推送须有对应授权。

创建/更新 ModelProfile 必填 `context_window_tokens` 和 `max_output_tokens`；输入额度为二者差值。`ModelProfile` 不接受 `max_input_tokens`。`Context.max_input_tokens` 是实际请求的可用输入额度；发现候选中的同名字段是服务商资料，两者继续保留。

## 任务、文件归属与模式切换

同会话的主执行按队列和任务占用规则协调。UltraBuild 的后台子任务可以在父图内部等待期间继续运行；`awaiting_children` 仍是活动 Run，不表示用户手动暂停，也不凭重复心跳添加新的轨迹记录。

模式切换用 `/runs/{id}/switch-mode`，携带源版本、代次、目标 `ultrabuild|deepbuild` 和稳定幂等键；事务安全收束已授权效果并保留任务进度、文件负责人、检查点和累计时长。没有切换时后续任务沿用当前选择。完整契约见[开发模式](build-modes.md)。

异步任务 `succeeded` 表示已交付、待协调者验收；`accepted` 才是验收通过。子任务消息的 `delivered` 以子图检查点确认消费为准。发送信息不能增加文件授权、改变任务合同、代替验收或重启完成工作；取消接受也不表示进程已经停止。详见[异步任务](../../../reference/api/async-agent-tasks.md)。

## 恢复、分叉、重放与数据

当前数据库只支持 `current-8`，不提供旧格式迁移或退役工具版本路由。保留当前历史、冻结输入、检查点、幂等身份、已结算 Operation 和文件归属，保证当前任务恢复能力。

continue 沿同一 Run/Thread 恢复，不重复已完成工具；历史 replay 显式创建关联 Run，可能重执行选定检查点之后的效果，须先预览和核对。消息分叉创建新的会话与模型上下文、共享当前工作区文件；`ForkCreate` 不接受历史文件恢复字段，不克隆在途审批/问题/工具现场。

`resumeRun(action=continue)` 也支持对 `failed` 显式申请受控续跑。必须使用该 Run 最新确认的检查点，通过会话／后续任务、开发许可、未知操作、活动进程和文件边界检查；派发前再次检查文件。恢复保留原执行身份，普通后台恢复不会自行重新打开终态。`retryTurn` 则创建新执行，可能重复效果；两者不可互相代用。详见[恢复规则](../../implementation/core-service/context-and-storage.md#失败任务的显式检查点续跑)。接口字段形状和数据库格式不变。

`cancelled` 仅在最后一条已应用用户答复为明确结束任务时，允许通过同一接口显式恢复收尾，并执行同等安全检查。普通取消任务返回 409，详情为 `cancelled_completion_required`。恢复收尾不提供新工具或执行自动验证，保留原检查点身份、进度和未完成验证义务；后台调度不会自动恢复取消任务。

`GET /runs/{run_id}/output-rate` 提供本地输出速率；可用 `invocation_id` 选择该 Run 的子 Agent，不传时选择根 Agent、排除子 Agent。运行中返回 3 秒窗口估算，终态返回总输出 Token／模型调用总耗时；缺失测量保持空值。每次模型调用的最终汇总保存在 `Attempt.output_performance`。详见[统计口径和存储边界](../../../implementation/core-service/model-output-rates.md)。

未知效果进入恢复核对状态，阻止后续冲突执行；“确认未执行”不会自动重新派发。取消不撤销已经发生的本机/远端效果。数据库恢复不回滚外部项目文件、模型请求、Git 推送或 Gist；停服备份、校验、受控替换与恢复审阅是独立流程。

`clear` 仅清空有效上下文/激活状态，保留历史和已捕获输入；已接受 Run 的输入与 epoch 不被重新解析。消息固定功能和相关 API/模型/存储已删除，共用 retention pins 仍用于保护分叉、检查点和其他恢复引用。

会话活动通过 `getSessionActivity` 读取，包括暂停但可恢复的运行，不能把开发执行许可的 active 状态等同于模型正在执行。`stopSession` 校验会话版本，持久请求停止相关运行、子任务和后台作业，再通知进程与连接收束；202 不是停止完成。查询活动的 `can_delete` 后仍须独立调用 `deleteSession`，最终事务检查不会允许中途新增任务或未知效果被删除。后台 Job 的 `cancelling` 保留执行占用，终态 `cancelled` 才表示执行器已经释放。项目文件不会随会话删除。

## 其他公共语义

- Provider 删除检查配置、会话、Agent、活动任务/作业及工作流引用。目录 `available` 是代码实现状态；SDK、凭据、模型能力和实际端点须另行验证。
- 技能可通过 `UserInput.selected_skill_ids` 显式选择，接受/派发时校验并在主模型调用前加载正文；不要求把使用指令拼进用户消息。子 Agent 不自动继承父 Agent 的完整技能激活和历史。
- Gist 默认公开，预览不外发；发布必须明确提交同一冻结摘要。删除 env 凭据只删除引用，不修改宿主变量。
- 工作流使用 agent/branch/approval/mcp_tool/subgraph，JSONLogic 条件和 super-step 调试；Schema 校验不能代替权限、引用、CAS 或副作用一致性。

## 当前操作目录

全部 160 项操作只在[操作目录](../../../reference/api/operations.md)维护，字段与条件约束见[模型说明](../../../reference/api/api-models.md)及 [OpenAPI](../../../reference/api/openapi/README.md)。
