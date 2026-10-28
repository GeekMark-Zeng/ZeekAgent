---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# CoreService REST、SSE 与运行契约

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回文档总索引](../../legacy-documentation-home.md)

> 版本：0.6；修订日期：2026-09-18；状态：运行语义基线，当前实现和验收范围见[任务清单](../core-service/implementation.md)。
> 依据：[架构设计](architecture-design.md)、[架构决策记录](../../design/decisions/original-decisions.md) 的 D01–D35 及最新用户答复。D29 已将 Python／JS 工作流代码节点移至 V2；V1 Shell 能力继续保留。
> 范围：核心服务公共协议；采用 LangGraph／LangChain 本体，不引入 DeepAgents。服务代码、依赖锁和阶段验收已建立，正式发布仍需整体及真实环境验收。

完整接口与字段定义见 [API 参考](../../reference/api/api-reference.md)、[数据模型](../../../reference/api/api-models.md)、[SSE 事件](../../../reference/api/api-events.md)；机器规范入口为 [OpenAPI YAML](../../../reference/api/openapi/openapi.yaml)，单文件分发版为 [OpenAPI JSON](../../../reference/api/openapi/openapi.json)。本文保留运行语义，精确请求/响应结构及补全后的操作目录以对应版本的 OpenAPI 为准。

## 1. 通用约定

- 路径统一以 `/api/v1` 开头。JSON 使用英文 `snake_case` 字段，时间为 UTC RFC 3339，标识为服务生成的不透明字符串。
- D21／D28 已确定仅loopback监听并校验Host／浏览器Origin，不需要客户端配对凭证；没有配对／客户端令牌接口。来源校验和网络范围校验由服务入口执行。
- 资源响应含 `id`、`version`、`created_at`、`updated_at`；`version` 为单资源单调递增整数。修改现有资源携带 `If-Match`，缺失返回 `428`，过期返回 `412`。
- 有执行副作用的 POST 必须带 `Idempotency-Key`；唯一键域为 `(method,normalized_path,Idempotency-Key)`，另外存储 `request_hash`，由规范化请求主体和影响语义的请求头（如 `If-Match`、`Content-Type`）计算。相同键和相同语义请求返回原接受结果，相同键不同主体或语义请求头返回 `409 idempotency_conflict`；请求哈希不进入唯一键域。幂等记录保留至关联操作及事件保留期均结束。
- 创建同步资源返回 `201`；执行／导入／导出等异步动作返回 `202`、稳定任务 ID 和 `Location`；删除成功返回 `204`。长任务由服务拥有，HTTP/SSE 断线不取消任务。
- 列表采用 `limit`、`cursor`、可选 `snapshot_cursor`；响应 `{items,next_cursor,snapshot_cursor}`。跨页游标固定查询过滤及排序，不能随下一页的新写入漂移。
- 原始消息、历史版本与公开运行记录保留；禁用／归档／删除等动作不能静默抹掉仍被审计或恢复引用的数据。物理回收依据保留策略和引用保护执行。
- 请求体未知字段拒绝；响应新增可选字段兼容，客户端忽略未知响应字段。正式稳定协议的破坏性字段／状态语义变更升主协议版本；候选阶段按明确决定替换契约时，须记录候选版本和客户端迁移。rc.68 的首条消息创建属于后者，详见[破坏性变更](../../reference/api/breaking-changes.md#rc67--rc68首条消息创建会话)。
- 所有响应带 X-Request-ID；错误正文保持相同请求身份。405 保留 Allow，获准 Origin 可读取 Allow 和下载的 Content-Disposition／Content-Range／Accept-Ranges；能力接口报告实际支持的五类工作流节点，执行器禁用时为空。

错误响应示例：

```json
{"error":{"code":"run_generation_conflict","message":"The run generation changed.","retryable":false,"request_id":"req_01","details":{"expected_generation":2,"current_generation":3}}}
```

| HTTP | 稳定错误码示例 | 客户端处理 |
|---|---|---|
| `400/422` | `invalid_request`、`invalid_workflow`、`invalid_tool_group`、`node_type_not_supported` | 修正字段或查询校验诊断；V1不支持的代码节点明确拒绝 |
| `403` | `local_access_required`、`permission_denied`、`origin_rejected` | 展示明确拒绝，禁止自行提高权限 |
| `404` | `resource_not_found` | 刷新资源列表 |
| `409` | `session_busy`、`approval_resolved`、`run_generation_conflict`、`merge_conflict` | 获取当前版本／状态后处理 |
| `410` | `event_cursor_expired`、`checkpoint_expired` | 按返回快照地址恢复读取；不自动换 checkpoint 执行 |
| `412/428` | `version_conflict`、`version_required` | 重新读取，不覆盖其他客户端决定 |
| `429/503` | `capacity_exceeded`、`dependency_unavailable` | 按 `Retry-After` 或依赖诊断处理 |

### 首条消息与创建会话

rc.69 起，POST sessions 以首条 input 原子保存会话、首轮和标题 Job，201 立即返回。初始标题是临时摘要，后台模型生成后更新；title_job_id 用于读取状态和最终用量。标题 Job 失败不影响首轮，手动改名优先。成功后不要重复发送首条消息；旧空会话正文仍不可用。[完整语义](../../../implementation/core-service/session-start.md)。

## 2. 身份与不可混淆的边界

| 标识 | 生命周期与关系 |
|---|---|
| `workspace_id` | 原目录及共享配置；纯聊天可为 null |
| `session_id` | 长期会话与父子树节点；包含默认模型／模式和独立工作副本引用 |
| `turn_id` | 一次用户输入及其后续响应的业务单元；排队输入先产生 Turn，引导输入关联当前 Turn 的输入记录 |
| `run_id` | 一次已接受的主执行，关联 Turn，冻结图／工作流／配置版本；未终结执行的继续保留Run，已终结执行的显式重放创建关联新Run |
| `generation` | Run 的执行代次；普通 Agent 引导生效后递增，工作流沿原检查点应用引导时保持稳定，与重试次数不同 |
| `attempt_id` | 一次实际执行尝试，含 `kind=graph/model/tool`、`attempt_number`、`parent_attempt_id`；恢复或重新调用生成新 ID |
| `invocation_id` | 一次主／子 Agent 或工作流调用；含父调用、角色、深度和发起代次；同调用内部重试保留此 ID |
| `operation_id` | 一次可能有副作用的具体操作，绑定参数摘要、目标和批准；结果不确定时不能仅生成新 ID 再执行 |
| `thread_id` | LangGraph 执行线标识；产品会话和框架执行线分开存储，不允许客户端任意改写 |
| `checkpoint_ref` | `{thread_id,checkpoint_ns,checkpoint_id,graph_version,config_digest}`；仅引用框架已确认持久化点 |
| `message_id` | 一条持久消息，含来源调用、attempt 和 `status=streaming/completed/failed/superseded`；失败尝试不拼接成最终回答 |
| `event_id`／`sequence` | 全服务持久事件的身份及提交顺序；与框架单次运行 `seq` 不同 |

同会话最多一个持有执行槽的实际活动主Run；等待审批／输入、暂停、取消清理或恢复核对期间仍持槽，直到明确释放。多个Turn及queued Run可以排队，queued不持执行槽。调度领取时以事务保证唯一槽拥有者；跨会话并行，子Agent受主Run权限与预算约束。

## 3. 资源与路径

下表全部路径省略公共前缀 `/api/v1`；`{id}` 均为该行资源标识。CRUD 的 PATCH 必须带版本，目录型资源只允许修改其可写来源。

| 资源／路径 | 方法 | 关键请求／响应字段与行为 |
|---|---|---|
| `/health`、`/capabilities` | GET | `status,storage,execution_backends,protocol_versions,providers,debug_capabilities,limits` |
| `/service/settings` | GET/PATCH | 全局限制、保留和搜索配置；搜索 `provider=tavily/brave` 默认tavily；响应 `effective,source,version`，敏感值不回显 |
| `/workspaces`、`/workspaces/{id}` | GET/POST、GET/PATCH | `root_path,name`；返回规范化路径、Git状态、执行后端可用性 |
| `/workspaces/{id}/configuration` | GET | `effective,source_layers,diagnostics,config_digest` |
| `/workspaces/{id}/configuration` | PATCH | 版本化修改项目配置层；省略/null/列表替换遵循配置契约 |
| `/workspaces/{id}/imports`、`/workspaces/{id}/exports` | POST | 工作区配置／可移植会话资料；`source_ref,selection`，返回 `job_id` |
| `/sessions`、`/sessions/{id}` | GET/POST、GET/PATCH | POST 使用 `workspace_id,input,mode,model_ref,execution_mode`，生成标题并原子接受首轮，返回 `SessionStarted`；GET/PATCH 仍为 Session |
| `/sessions/{id}/tree`、`/sessions/{id}/messages` | GET | 会话树；分页消息 `content_blocks,agent_name,attempt_id,status,source_ids` |
| `/messages/search` | GET | `query,workspace_id,session_id,role,agent_name`；返回命中片段与消息引用 |
| `/messages/{id}` | GET | 读取单条持久消息及其状态、版本和来源 |
| `/sessions/{id}/turns` | GET/POST | `input,busy_action=reject/queue,model_ref,mode`；创建 Turn及Run或排队项 |
| `/turns/{id}`、`/turns/{id}/runs` | GET、GET/POST | Turn状态；显式重新执行已终止任务可创建新Run，记录 `retry_of_run_id` |
| `/sessions/{id}/fork-previews`、`/sessions/{id}/forks` | POST | 消息分叉预览与确认；详见第7节 |
| `/sessions/{id}/checkpoints` | GET | 保留checkpoint及 `recoverable,reason,superstep,protected_by` |
| `/sessions/{id}/exports` | POST | `format=html/markdown/json,include_subagent_details,include_artifacts`；返回导出任务 |
| `/sessions/{id}/share-previews`、`/sessions/{id}/shares` | POST | Gist预览及显式发布；`visibility=public` 默认值、`preview_id,content_digest` |
| `/runs/{id}`、`/runs/{id}/attempts` | GET | 状态、代次、冻结版本、预算、checkpoint核对状态；各次真实尝试 |
| `/runs/{id}/inputs` | POST | `kind=steer/answer,input,expected_generation,question_id`；返回待处理输入ID |
| `/runs/{id}/cancel`、`/runs/{id}/resume` | POST | 取消或恢复；携带 `expected_generation,expected_version`，恢复含锚点／答复 |
| `/runs/{id}/resume-previews` | POST | 历史checkpoint重放预检；返回 `preview_id,checkpoint_ref,impact_digest,side_effects,file_differences` |
| `/runs/{id}/invocations`、`/invocations/{id}` | GET | 调用树、进度、公开结果、用量、父调用和代次 |
| `/runs/{id}/artifacts`、`/runs/{id}/operations` | GET | 产物及副作用账本，操作结果 `not_started/running/succeeded/failed/unknown` |
| `/operations/{id}`、`/operations/{id}/resolutions` | GET、POST | 读取操作；以版本、digest和证据记录未知结果，核对不会自动重跑操作 |
| `/runs/{id}/processes`、`/processes/{id}` | GET | 受控Shell进程列表与状态、退出码、超时、输出产物和所属Run／代次 |
| `/processes/{id}/stop` | POST | `expected_version,expected_generation,reason`；返回202并停止进程树，不支持交互式终端输入 |
| `/runs/{id}/snapshot`、`/events` | GET | 原子业务快照与SSE；`session_id,run_id,after`过滤，见第5节 |
| `/runs/{id}/questions`、`/runs/{id}/inputs` | GET | D38：持久问题与输入状态的只读分页；不依赖事件保留期 |
| `/approvals`、`/approvals/{id}` | GET | `status,operation_id,request_version,action_digest,scope_options,expires_at` |
| `/approvals/{id}/decisions` | POST | `decision,expected_version,action_digest,edited_args,grant_scope`；详见第6节 |
| `/grants`、`/grants/{id}` | GET、DELETE | 授权范围、指纹、有效期、来源与撤销；高危逐次批准不生成Grant |
| `/grants/{id}` | GET | 读取单项可复用授权及撤销状态 |
| `/working-copies/{id}`、`/working-copies/{id}/changesets` | GET、GET/POST | 副本基线；创建稳定审核快照与文件清单 |
| `/changesets/{id}`、`/changesets/{id}/files` | GET | `base_snapshot_id,digest,path,old_path,kind,before_hash,after_hash,binary` |
| `/changesets/{id}/decisions`、`/changesets/{id}/apply` | POST | 分文件／整批接受拒绝；应用审核结果，详见第8节 |
| `/workspaces/{id}/git-operations` | POST | 显式 `action=commit/push/pull,target,branch,expected_head,message`；不由接受文件自动触发 |
| `/agents`、`/agents/{id}` | GET/POST、GET/PATCH/DELETE | `name,type,extends,tools,skills,sub_agents,permission,model_ref,source` |
| `/providers`、`/providers/{id}` | GET/POST、GET/PATCH/DELETE | `protocol,base_url,credential_ref,model_profiles,embedding_profile` |
| `/providers/{id}/models`、`/providers/{id}/tests` | GET、POST | 发现／手动模型及能力；最小连接测试结果与诊断 |
| `/providers/{id}/models/discover` | POST | 显式刷新远端模型发现；models GET只读缓存/声明，探测失败保留手动定义 |
| `/credentials`、`/credentials/{id}` | POST、GET/DELETE | 写入系统钥匙环或登记env引用；GET仅返回 `source,status,diagnostics`；无口令解锁／fallback接口 |
| `/skills`、`/skills/{id}` | GET/POST、GET/PATCH/DELETE | 目录索引、标准正文、来源、启禁与校验诊断；读取生态文件诊断宽容 |
| `/skills/validations`、`/skills/import-plans` | POST | 标准校验、Git／本地导入预览，`source_ref,diagnostics,conflicts` |
| `/plugins`、`/plugins/{id}` | GET、GET/PATCH/DELETE | 已安装组合包、独立命名空间、激活和组件状态 |
| `/plugins/import-plans`、`/installation-plans/{id}/execute` | POST | 来源、依赖、隔离环境、变更／权限预览；批准后安装，失败不激活 |
| `/installation-plans/{id}` | GET | 读取安装计划、digest、依赖、批准状态和诊断 |
| `/mcp-servers`、`/mcp-servers/{id}` | GET/POST、GET/PATCH/DELETE | transport、声明配置、来源、启禁、认证状态；不回显密钥 |
| `/mcp-servers/{id}/connections` | GET/POST/DELETE | 会话级生命周期、`execution_context,status,last_error`；隔离stdio在容器内运行，宿主MCP显式标记受信任 |
| `/mcp-servers/{id}/tools`、`/mcp-tools/{id}` | GET、PATCH | 工具schema、启禁、首次目录确认状态；工具全名按来源消歧 |
| `/mcp-servers/{id}/authorizations`、`/authorizations/{id}` | POST、GET | 返回OAuth授权URL及事务状态；回调仅更新对应事务，客户端负责打开浏览器 |
| `/authorizations/{id}/callback` | GET | OAuth协议回调：验证单次state及事务，code/error恰一；不返回Token，不允许任意重定向 |
| `/workflows`、`/workflows/{id}` | GET/POST、GET/PATCH/DELETE | 元数据、当前版本、启禁及依赖；运行版本不可变 |
| `/workflows/{id}/versions`、`/workflow-validations` | GET/POST、POST | YAML／JSON定义、schema、类型、条件、循环、依赖／权限诊断 |
| `/workflows/{id}/versions/{version_id}` | GET | 读取固定工作流版本与其依赖digest |
| `/workflow-conversions` | POST | `source=conversation/yaml/graph,source_ref`；生成草案及推断说明，不自动保存或执行 |
| `/workflows/{id}/runs` | POST | `version_id,session_id,input,debug`；与普通Run共享调度、审批和事件 |
| `/runs/{id}/debug/state`、`/runs/{id}/debug/breakpoints` | GET、GET/PUT | 脱敏State投影、显式子图路径和断点；不能指定任意宿主对象 |
| `/runs/{id}/debug/step`、`/runs/{id}/debug/updates` | POST | 单super-step前进；schema校验的State修改或合法替代输出 |
| `/memories`、`/memories/{id}` | GET/POST、GET/PATCH/DELETE | `scope,content,category,confidence,source,never_forget,status` |
| `/memory-search`、`/memory-extraction-jobs` | POST、GET | 中英文关键词／语义搜索、模式与注入分数；后台提取状态 |
| `/sessions/{id}/context`、`/invocations/{id}/context` | GET | 实际输入投影、来源、token预算与估算标记，不输出内部推理因果 |
| `/sessions/{id}/context/pins` | GET/PUT | 固定消息ID及token占用；整体超预算明确暂停 |
| `/sessions/{id}/context/compressions` | POST | `action=preview/apply,preview_id,expected_context_version`；保留原始历史 |
| `/sessions/{id}/context/clear` | POST | 清有效上下文，保留历史；活动Run中只安排下一轮生效 |
| `/commands`、`/commands/execute`、`/catalogs/{kind}` | GET、POST、GET | 命令元数据；`name,args,session_id`；补全 Agent／模型／Skill／MCP数据 |
| `/artifacts`、`/artifacts/{id}`、`/artifacts/{id}/content` | POST、GET、GET | V1文本／图片上传，内容摘要、MIME、大小；导出／完整工具输出下载 |
| `/jobs/{id}` | GET | 导入、安装、导出、分享、索引等非主Agent任务状态及结果引用 |

创建Turn示例；`busy_action=queue` 不将新输入偷换成引导，Plan切换须用户显式请求：

```json
{"input":{"content_blocks":[{"type":"text","text":"Review the module."}],"attachments":[],"mentioned_agents":["code-reviewer"]},"mode":"plan","model_ref":"provider_a/model_b","busy_action":"queue"}
```

接受响应示例：

```json
{"turn_id":"turn_01","run_id":"run_01","status":"queued","generation":1,"version":1,"links":{"run":"/api/v1/runs/run_01","events":"/api/v1/events?run_id=run_01"}}
```

## 4. 运行状态、引导与停止

| 状态 | 进入条件 | 允许的后续动作 |
|---|---|---|
| `queued` | 已接受且等待调度 | 开始、取消；不占模型容量 |
| `running` | 实际执行尝试已启动 | 安全边界引导、等待审批／输入、暂停、取消、成功或失败 |
| `waiting_approval` | 已有持久审批且图确认暂停 | 决策后恢复；取消；审批等待不计运行时长 |
| `waiting_input` | 用户问题、pin超限等需要输入 | 合法答复／修改后恢复；取消 |
| `paused` | 断点、预算耗尽或可恢复节点失败 | 带版本恢复、debug step、取消 |
| `cancelling` | 取消请求已接受并禁止新派发 | 清理完成后 cancelled；副作用未知则 recovery_required |
| `recovery_required` | 图／业务记录不一致或操作结果未知 | 核对并明确选择恢复／终止；禁止盲目重试 |
| `succeeded/failed/cancelled` | 已完成终结核对 | 查询；显式新Run；从保留checkpoint恢复须重新校验锚点 |

`status` 是业务状态；另有 `checkpoint_sync=unverified/confirmed/mismatch`、`pending_input_ids`、`pending_approval_ids`。并行分支中有人等待但其他分支仍在运行时，Run仍是 `running`，客户端显示待审列表；只有图实际暂停后进入等待状态。

引导请求绑定 `expected_generation` 和 Run版本。服务先持久化为 `pending`，在安全边界同事务更新输入状态并发出 `input.applied`。普通 Agent 递增 generation；版本 20 起的工作流，以及版本 22 起尚未完成 run_workflow 工具调用的对话，保持代次与原生任务身份，按输入 ID 跟踪新指令，避免重跑已完成节点或废弃待答问题。工作流 Agent 在模型边界接收引导，未派发的过时工具建议必须重新判断；已派发操作按既有恢复规则处理。纯逻辑节点不将自由文本隐式转换为类型化 State，修改 State 使用调试接口。接收请求不等于立刻生效，状态为 `pending/applied/rejected/superseded`。

每次模型／工具／子调用发起前检查generation；旧代次未发起的操作取消，已经发起的操作记录真实结果。旧代次子Agent停止新派发，不能把迟到结果当新目标产物；保留其来源和已产生文件变化。代次变化不等于撤销既有副作用。

同一代次的多个待处理输入按 Run `pending_input_ids` 中的接受顺序生效；该顺序是持久事实，不由 UTC 时间或 SSE 保留记录重建。图片输入投影保留 artifact 引用和 detail，原始输入资源与消息来源关联可读回。

`cancel` 先返回202并进入cancelling；工具层停止进程树、关闭对应连接并核对操作。取消不能承诺远端写入撤销。重复取消幂等；终态不会因迟到回调自动回到running。客户端断线保持后台运行，模型／模式更改下一Turn生效。

D39 主模型选择顺序：本轮非空 `model_ref` → 会话 `model_ref` → 主 Agent 显式模型 → 工作区配置 `model_ref` → 服务 `default_model_ref`。本轮省略沿用该顺序；显式 null 跳过会话模型，回到 Agent／工作区／服务三级。全部缺失则返回明确的缺少配置诊断，不自动选择第一个 Provider。Turn 接受时将有效模型、能力声明、配置摘要及选择来源冻结；排队后的默认值修改不改变该 Turn，凭据撤销和权限收紧仍须在每次实际请求前复核。

默认约束（D27）：每主任务最多5子Agent，全服务最多10模型请求；工具120秒可覆盖；任务累计运行60分钟暂停，审批等待不计。模型统计包括子Agent、摘要和记忆提取，等待容量不算实际模型执行；费用无默认金额上限。具体计时与排队指标对客户端可见。

D40 修订：V1 只展示 token／费用，`Limits` 不接受 `token_budget`、`cost_budget`；这两类硬预算移到 V2。未知用量/费用仍返回 null，不作为零或虚构价格累计。运行时长、并发数、工具超时，以及上下文窗口和 pin 超限检查继续属于 V1。

### 4.1 非交互Shell与受控后台进程

D31已确认V1保留非交互Shell、实时stdout／stderr、退出码、超时、进程树取消，以及受控后台任务查询／停止。进程由已授权的工具执行创建；普通命令工具返回 `process_id` 或最终结果，后台化不解除Run权限、预算与generation约束。PTY及交互式stdin留至V2。

Process响应包含 `id,version,run_id,invocation_id,operation_id,generation,execution_context,command_digest,status,started_at,finished_at,exit_code,termination_reason,stdout_artifact_id,stderr_artifact_id,output_cursor`；`exit_code` 未知时为null。状态为 `starting/running/stopping/exited/failed/recovery_required`；timeout与取消通过 `termination_reason` 区分，不能伪造成功退出码。

stop绑定进程版本及所属generation，重复提交幂等。重启后以受控执行器标识核对进程身份及结果，不能仅凭可能复用的PID认领或杀进程；无法确认存活／退出结果时进入recovery_required，不自动重跑原命令。后台进程状态与输出通过SSE及完整输出产物查询。

## 5. SSE、去重与快照续订

单一 `/events` 端点支持 `session_id` 或 `run_id` 过滤，以及服务级配置／MCP事件。过滤器在游标中固定；不允许拿另一订阅条件的游标跳过事件。SSE `event` 为业务类型、`id` 为不透明游标，`data` 为统一envelope；注释心跳不占sequence。

```text
id: cursor_01
event: message.delta
data: {"schema_version":"1.0","event_id":"evt_01","sequence":1042,"session_id":"session_01","turn_id":"turn_01","run_id":"run_01","generation":2,"invocation_id":"inv_01","attempt_id":"attempt_03","timestamp":"2026-09-05T10:00:00Z","type":"message.delta","payload":{"message_id":"msg_07","block_id":"block_01","delta_index":4,"text":"result"}}
```

sequence 为应用事件表全局提交顺序，允许过滤后不连续；时间只用于展示。框架seq存为内部诊断，不作为公共游标。事件先与业务投影提交，再发布；只重放已提交事件。

| 事件 | payload 必需语义 |
|---|---|
| `run.created/status/finished`、`attempt.started/finished` | `status,reason,version`；attempt另含类型、次数及被替代尝试 |
| `message.delta/completed/failed`、`reasoning.delta` | `message_id,block_id,delta_index`；完成带最终内容引用与hash，公开reasoning可能缺省 |
| `tool_call.delta`、`tool.execution` | `tool_call_id,operation_id,tool_name,status`；输入／输出引用、错误与未知结果 |
| `subagent.event`、`phase.change` | 调用树、阶段、开始／完成／跳过及原因，公开上下文引用 |
| `approval.request/resolved`、`input.request/accepted/applied` | 请求ID、版本、操作摘要；实际生效generation |
| `checkpoint.confirmed`、`recovery.required` | checkpoint_ref、对应superstep、核对结果与可执行恢复动作 |
| `token.usage`、`context.changed/compressed`、`memory.changed` | 实际或估算用量、来源与上下文版本；缺失值为null而非0 |
| `changeset.changed`、`artifact.created`、`job.status` | 资源ID、version、hash及结果引用 |
| `process.status/output` | `process_id,status,stream,output_offset,artifact_id`；输出含代次与attempt，按进程／流／偏移去重 |
| `mcp.status`、`configuration.changed` | 服务／配置ID、version、状态及脱敏诊断 |

客户端首先按event_id或sequence去重；消息增量再按 `(message_id,attempt_id,block_id,delta_index)` 去重。attempt变化必须创建独立输出尝试，不能把失败前缀和新尝试拼成一个回答；最终消息标明有效attempt，失败输出保留审计状态。重放迟到事件不会重复累计token或重复执行工具。

重连使用 `Last-Event-ID`，首次可用 `after`。D37 已确认非空请求头优先，空/缺省头才使用 `after`；两值不同不构成错误，选中游标无效仍报错且不回退。此规则兼容原生 EventSource 保留 URL 并更新重连头的行为。D36 已确认：无游标时 Run 回放仍保留的全部事件，服务/会话从当前时刻开始；后两者应先建立事件流再读取业务资源。保留窗口内提供至少一次补发；不承诺网络端到端exactly-once。SSE默认保留7天，慢消费者通过断流重连续订，不能无限占内存或阻塞Run。

`GET /runs/{id}/snapshot` 在同一数据库读快照中取得Run、会话原始消息视图、审批、调用、问题、输入及业务游标，返回 `{snapshot_version,snapshot_cursor,run,messages,approvals,invocations,questions,inputs,checkpoint_sync,page_links}`；大型数组只返回首批及固定快照分页引用。客户端加载快照后仅消费cursor之后事件，避免快照／订阅空隙。

D38 已确认：`RunQuestion` 保存 `id,version,created_at,updated_at,run_id,generation,status,prompt,input_schema,reason,input_id`。状态为 `pending/answer_received/answered/superseded/cancelled`；`answer_received` 表示答案已接受、尚未在执行边界应用。`RunInput` 保留全部状态及原始输入，SSE 清理不会删除它们。`GET /runs/{id}/questions` 与 `GET /runs/{id}/inputs` 支持现有分页参数，快照 `page_links` 直接引用捕获时的固定视图。

过期游标在发送SSE头之前返回 `410 event_cursor_expired`，附 `snapshot_url,earliest_cursor`；不得静默从最新开始。数据库恢复／重建导致游标不属于当前event epoch同样返回410。分页快照引用过期也返回410。框架checkpoint只能作为最近核对引用附带，不宣称与业务快照跨连接原子一致。

## 6. 审批、并发客户端与授权

ApprovalRequest包含 `id,operation_id,run_id?,job_id?,generation?,interrupt_ref?,request_version,action_digest,normalized_action,target,allowed_decisions,allowed_grant_scopes,status,expires_at`。Run/Job恰有一个所有者，以覆盖非Agent安装与分享任务；digest覆盖工具名、规范化参数、目标映射、执行环境和相关内容版本，客户端不能只提交“approve”而无锚点。

审批正文的 expected_version 对比 request_version，If-Match 对比资源 version，二者独立校验；不能假设两个计数器始终相等。普通资源操作中，正文 expected_version 与该资源 ETag/version 保持一致。

```json
{"decision":"approve","expected_version":3,"action_digest":"sha256:abc","grant_scope":"none","edited_args":null}
```

通过事务CAS保证第一个合法决定生效；相同幂等键返回原决定，不同决定或过期版本返回409／412及当前决定。批准结果与 `approval.resolved` 同事务，随后恢复任务入队；图执行仅向指定interrupt提交对应答复，不能按列表顺序猜测多审批；没有图interrupt的安装等Job通过其持久状态继续，不创建虚构的Agent Run。

D47 明确覆盖工作区文件操作：已授予 workspace_full 时，边界内文件读写、批量/递归删除不触发额外高危确认；权限配置文件的内容修改同样适用，但不自动改变强制权限或激活外部目标。真实越界目标及工作副本审核合入按各自既定规则处理。

允许edit时重新校验参数、权限和digest，形成新请求版本并重新判断是否需要审批，旧批准不会授权变更后的危险操作。高危动作逐次确认且 `grant_scope=none`；普通越界／网络可选择服务提供的session/workspace/user范围。批准不保证操作执行成功。

Run恢复前重新检查实时撤销、配置禁用和权限上限；快照不能冻结旧授权。分叉只重新验证可继承Grant，不复制未决ApprovalRequest。D28已确认回环监听和Origin／Host检查，不增加配对凭证。

D28按用途授权网络：启用Provider／MCP配置时确认其目标用途；其他目标按域名／端口授权，重定向重新检查实际目标。隔离命令与stdio使用容器网络，宿主MCP明确标记受信任。`execution_context`和授权摘要记录这些边界；服务不宣称能控制远程MCP内部权限。

D33凭据来源仅为 `system_keyring/env`。系统钥匙环不可用返回 `system_keyring_unavailable`，环境变量缺失返回 `env_missing`；不明文降级，不提供口令解锁或口令加密fallback。env引用删除仅删除服务的引用配置，不删除宿主环境变量。读取凭据状态不回显密钥／Token，写入敏感值不进入事件、日志或checkpoint。

## 7. 消息分叉与原执行线恢复

D19采用两条独立操作：消息前缀重建新session/thread及工作副本；原执行线使用其保留checkpoint恢复。不克隆运行中的pending writes、审批或子图现场，不接受客户端自填目标thread_id。

分叉预览请求 `{message_id,expected_message_version}`；响应 `preview_id,history_prefix_hash,requested_message_id,projection_boundary,omitted_open_group_ids,file_snapshot_ref,diagnostics`。确认请求绑定preview及hash，历史／文件锚点改变则返回409；新会话初始不自动执行继承的工具调用。

边界落在未闭合tool-call/result组时，原始消息前缀仍作为只读历史继承；有效模型输入投影回退到最后完整工具组，并明确返回被省略的未闭合组。不能伪造工具成功结果或把未执行调用重新执行。部分流式assistant消息仅作为标注截断的历史，非已完成回答。

文件快照只能对应已捕获的稳定边界，不能伪装成任意token时刻；若所选消息没有精确文件锚点，预览列出可用边界及影响，由确认请求明确选定，不静默还原当前共享原目录。未决审批／活动操作不复制，新分支重新计算权限。

恢复请求 `{checkpoint_ref,expected_generation,expected_version,action=continue/replay,resume_values}`；仅接受同执行线、保留且图／配置可兼容的checkpoint。continue继续未终态Run，保留Run ID并新增graph attempt；replay重新执行历史后续节点时创建 `origin_run_id` 关联的新Run并保留thread，避免重写原终态记录。两者都必须先取得该会话执行槽。

锚点不存在或过期410；副作用不确定409并进入recovery_required。重放预检返回潜在副作用和文件状态差异，replay请求还须携带 `preview_id,impact_digest`，确认锚点及影响后才调度；不能按跨thread现场复制处理。显式replay是新的用户动作，迟到回调不能替代它重新打开终态任务。

## 8. 变更审核、导出与公开分享

Changeset为不可变文件树提案，支持add/modify/delete/rename/binary；rename的旧／新路径是一个审核单元。决策请求 `{changeset_digest,expected_version,decision,selection:{file_ids}|{all:true}}`；接受／拒绝只影响指定快照，不污染后续新提案。

apply绑定已接受文件、基线及目标当前hash。目标漂移时返回冲突清单；多文件使用持久apply日志逐项记录 `pending/applied/conflict/unknown`，不承诺文件系统批次原子事务。崩溃后核对实际hash，只继续已确认安全部分；binary以内容hash验证，不强行文本合并。

接受只将审核文件应用到原目录，不自动commit或push。Git写请求必须显式目标仓库／分支和expected HEAD，通过受控入口执行；已接受文件不构成后续远程推送授权。

D23仅定义V1文本／图片输入；保留原附件和历史，模型不兼容时返回输入投影诊断。输出仅公开reasoning和实际注入来源；音视频／文档解析不由此API隐含纳入V1。

D24导出HTML／Markdown默认主对话和子摘要，JSON可选完整公开记录，图片／大产物按选择附带。Gist显式触发且**默认public**；先生成可审阅内容、可见性、附件排除清单及digest，发布请求必须引用未过期预览并确认同一digest。内容或可见性变化重新预览，发布返回实际URL及可见性；不把预览当已发布。

## 9. 工作流调试与配置快照

工作流版本定义输入／输出／State schema、五类V1节点 `agent/branch/approval/mcp_tool/subgraph`、条件表达式、有界循环、reducer、依赖、权限、超时和可选布局数据。validation返回 `{valid,diagnostics:[{path,code,message,severity}],compiled_graph_digest,capabilities}`。布局不执行；条件表达式不执行任意宿主代码。

D29将Python／JS工作流代码节点移至V2。V1导入、保存、校验或运行含 `code` 节点的定义时返回422 `node_type_not_supported`，诊断包含节点路径、请求类型和 `supported_types`；不得静默跳过、删除或转换为其他节点。该范围调整不取消Agent的受控 `run_shell` 工具或D31后台进程能力。

每个Run固定workflow_version及config_digest。运行中编辑生成新版本，不篡改恢复图。`debug/step` 仅在paused且checkpoint已核对时接受，返回202并推进一个super-step；并行节点属于同一步。breakpoint使用 `{graph_path,node_id,when=before/after}`，内部断点仅显式可发现子图支持。

debug/state为脱敏投影，含 `checkpoint_ref,superstep,next_nodes,values,editable_fields`；不暴露密钥、连接、句柄。更新须满足schema及允许修改字段，经 `update_state` 创建分支checkpoint；它不是文件回滚。节点skip必须提交schema合法的替代输出或引用已定义默认值，否则422。

具体字段规则：values 为顶层 State 字段映射；editable_fields 仅列出已声明且使用 replace 语义的字段。普通更新不改写输入、节点输出、累计 reducer 或内部运行身份。并行更新来源不明确时，可指定已完成的 node_id 作为分支来源；其后的步骤按新分支执行。存在原生待答中断时先回答问题；skip 仅替代当前失败节点，多个并行待答中断通过 inputs 处理，避免作废其他待答问题。断点集合具有独立版本，运行暂停时修改；读取子图使用显式逻辑 graph_path。

AGENTS、Skill、Plugin和Provider目录响应均带来源／覆盖诊断。D25列表整体替换、Plugin独立命名空间、裸名仅唯一时解析；`clear`只清当前有效上下文。D26安装计划包含隔离环境及依赖，审批前不安装，安装失败不激活。

## 10. 持久化提交与崩溃核对

业务状态变更、标准消息投影、输入／审批／操作账本及相应业务事件在同一应用事务提交，事务外发布SSE通知；未发布通知可从事件表补发。流式增量按有界批次落库，不在token频率下长期占写锁。

官方checkpoint与Store使用其独立连接／事务。图输出完成并不证明业务投影同步完成；业务终态记录 `checkpoint_sync=unverified`，核对线程／namespace／checkpoint及Run关联后才标confirmed并发布 `checkpoint.confirmed`。同步durability也不提供跨库组件原子提交。

D30已确认服务重启自动恢复持久队列与可判定安全的任务。启动时扫描非终态Run与unknown操作，读取框架最新保存状态和task writes，比较图版本／代次／操作ID；可确定结果则补写业务投影及事件，再重新调度安全可续跑任务。待审继续待审，不确定副作用进入recovery_required。投影补写以稳定关联键幂等，不重新执行已查明成功的副作用；已完成且可核对的同一操作不重复要求审批，授权撤销仍实时重判。

审批已落库但恢复未发起时只补入队；工具已写外部系统但结果未落库时先查操作结果，无法查询且无远端幂等键则要求核对。事件至少一次交付与HTTP幂等不能推出文件／网络端到端exactly-once。

默认保留最近100个checkpoint，但保护待审、分叉引用及增量祖先依赖；受保护数量可超过100。请求过期锚点返回410，不自动选近似点。升级备份保留5份；会话和记忆默认不删。备份／回滚及产物清理按已接受的整体技术方案落实，恢复正确性仍须在实施后验证。

## 11. 已确认实施边界与验证工作

D28–D35于2026-09-06收到用户答复，实施边界如下；文档进入定稿候选，仍待用户整体确认，不代表代码实现已获授权。

| 决策 | 已确认内容 | 契约落实或规划边界 |
|---|---|---|
| D28 | 回环／Origin／Host；按用途授权Provider/MCP目标；重定向复核；隔离stdio容器运行、宿主MCP受信任 | 第1／6节落实，无token配对 |
| D29 | Python／JS工作流代码节点移至V2 | V1仅五类节点，遇code明确拒绝；Shell继续保留 |
| D30 | 重启自动恢复安全任务、待审保持待审、不确定副作用暂停 | 第10节核对后调度，避免重复副作用和重复审批 |
| D31 | V1非交互Shell、实时输出及受控后台任务查询／停止；PTY V2 | 第3／4.1节提供process资源与状态、退出码、输出引用 |
| D32 | V2优先原生DeltaChannel实测；更新新增权限／执行依赖仍审查；同步授权跨设备重验证 | V1仅预留边界，不开放市场／云同步实现，不把beta接受转化为已启用增量存储 |
| D33 | 凭据仅系统钥匙环或env，无口令fallback | 凭据状态及 `system_keyring_unavailable/env_missing` 诊断；无解锁端点 |
| D34 | 默认Tavily，Brave可选 | 搜索配置记录来源与凭据引用，仍执行按用途网络授权 |
| D35 | 接受整个技术栈方案 | Python3.12、Pydantic2、SQLAlchemy2异步、aiosqlite、Alembic、HTTPX、PyYAML、jsonschema、python-jsonlogic、uv、setuptools、ruff、mypy、pytest；精确版本锁定及运行验证尚未完成 |

凭据、搜索及整体技术栈选择已定，不再列为待选择问题。精确依赖版本与锁文件、beta接口组合兼容、跨平台运行及恢复验证是获准实施后的工作，不能将技术栈接受等同这些验证已通过。

实施获准后按影响范围验证：HTTP重复接受与版本冲突；多客户端审批CAS；generation拒绝旧派发；SSE重放去重及410快照续订；未闭合工具组分叉投影；checkpoint与副作用核对；rename/binary审核冲突；super-step及显式子图debug。测试以可观察行为为准，不重复多层覆盖同一分支。

验证记录：本轮仅编写并检查Markdown规格，未运行测试或完整测试集；尚无本地兼容、恢复或性能验收结论。

## 11. D54–D58 导出、分享与 Job 恢复补充

导出在接受时冻结历史和附件引用；有附件选项时返回 ZIP、清单及相对引用，无附件为单文件。图片与非图片独立选择，所选附件缺失/校验失败报错。Gist 仅附选中 UTF-8 文本，二进制明确排除；预览冻结内容和可见性，一份预览仅接受一次发布任务。有效期内接受后，排队期间到期不取消已接受发布。

新增 GET `/jobs/{id}/operations`，分页语义与 Run 操作列表一致；POST `/jobs/{id}/resume` 需要 Idempotency-Key、Job If-Match 和一致的 expected_version，仅恢复 failed/recovery_required。未知、在途或已 abort 的副作用阻止恢复；确认成功者复用结果，仅确认未执行者重新派发。原载荷和目标不变，网络执行重新读取当前凭据。完整默认额度和边界见[交付说明](../core-service/features/exports.md)。

## 12. D59–D62 相关记忆与上下文读回

自动检索在每次模型调用前依据本轮原文及已生效引导/回答执行，用户和当前工作区合并后最多 top_k。retrieval_enabled 默认 true；max_injected_tokens 默认 2048，两者可由用户/项目配置覆盖。记忆是不能授权的不可信事实，永久保存不等于始终注入。故障可诊断降级，但显式 Store 读取/搜索不使用索引正文代替事实。

Context 在原生模型输入边界按 attempt 捕获，session/invocation 查询只返回最后已提交记录，尚无记录时 404。来源保存 ID、版本与摘要，不在 Context 重复保存记忆正文；estimated_input_tokens 与 provider usage 独立。I17b 已接入派发前完整输入估算和超限暂停；估算包含工具/响应格式开销并提供明细诊断，预检拒绝不生成新的 Context。自动摘要、精确计量和压缩继续由 I17 实施。


## D63–D68 工作副本准备补充（2026-09-07）

工作区会话创建仍返回 201 Session，并以 working_copy_id 指向 preparing 资源；后台 working_copy Job 的稳定采集时间才是实际文件基线时间。WorkingCopy 增加必填 job_id、可空 captured_at 和 diagnostics，ready 之前不得派发该会话 Run。无工作区会话无准备 Job。

GET WorkingCopy 返回当前 ETag；准备 Job 的后续 job.status 事件关联 session_id。failed 保留会话和诊断，通过 GET Job 后带当前版本 POST Job resume 显式继续。重启时安全准备任务重新排队：已落库的基线继续复用；尚未落库才重新采集。成功 JobResult 为 working_copy，带 working_copy_id、snapshot_id 和实际 root_path。

具体 Git/非 Git 支持、排除与额度规则见 D63–D68 和[工作副本实施](../core-service/features/file-snapshots.md)。本批未增加新的审核/apply 能力。


## D69–D74 审核与应用补充（2026-09-07）

createChangeSet 由同步 201 改为异步 202 JobAccepted，If-Match 校验 WorkingCopy。采集预留与 Job 接受在同一事务中，完成后 changeset JobResult 返回 changeset_id。GET ChangeSet 与文件分页读取冻结提案，decisions 只更新当前提案的审核状态，不修改任何文件。

ChangeFile 增加 before_state/after_state、依赖项、完整内容 Artifact、预览省略原因与 applied 标记。FileState 区分普通文件与目录，文件状态包含 digest、byte_length、executable；null 表示路径不存在。Apply 的 expected_target_states 按相对路径校验完整前置状态，替代旧的 expected_target_hashes，rename 的两端都必须提供。

apply 仅处理已接受、未应用且依赖齐全的项。先预检全部选择，已有冲突零写入；执行中发生冲突则停止剩余项，成功项推进累计基线。初始基线受保护，旧提案若相关路径基线已变化不能覆盖新结果。默认无文本自动合并或 force 覆盖。显式 refresh_target_base 用于读取原目录当前状态并重新审核，不修改项目文件。

POST /changesets/{id}/abandon 是新增的补齐接口：只有中断的合入 Job 且全部 Operation 已核对，才取消旧 Job 并创建只结算成功项的后台任务。仍有 unknown/running 或 Job 正在运行则拒绝；不能通过放弃绕过未知效果。原 Job resume 继续复用相同身份和冻结动作。

changeset.changed 可以来自无 Run 的会话/Job，因此 run_id 和 generation 可空；job.status 与 changeset.changed 都用于通知读回最新版本。规范 rc.13 为 146 操作/109 路径/284 模型；完整实现与平台边界见[审核实施说明](../core-service/features/changesets.md)。


## 2026-09-19 生命周期补充（rc.70）

工作区归档阻止新会话/分叉/Run，已接受执行继续。工作区 DELETE 级联逻辑删除会话；会话 DELETE 接受 session_delete Job 并物理清理可回收记录及托管文件。两者均需要版本和幂等头，活动依赖和未知 Operation 拒绝删除。共享版本/内容按引用保留，普通入口隐藏删除状态，维护列表 deleted=true 允许查询清理信息。删除会使既有分页快照失效，并使相关已退役创建幂等响应返回 410。原生检查点使用 LangGraph adelete_thread。实现及升级边界见[生命周期说明](../core-service/features/resource-lifecycle.md)。
