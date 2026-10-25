---
status: current
reviewed: 2026-10-17
---

# 异步 Agent 任务监督接口

异步子任务使用开发任务内固定的 `task_id`，不以一次模型调用或 Run 作为身份。客户端根据当前 Run 的 `development_id` 查询任务，查看原 Agent、依赖、文件范围、执行状态及待送达消息。切换模式后仍可查看同一任务；临时由主 Agent 处理时，子任务控制暂停，原归属保留。

| 接口 | 操作 ID | 用途 |
|---|---|---|
| `GET /api/v1/developments/{development_id}/agent-tasks` | `listAgentTasks` | 列出整个开发任务的子任务 |
| `GET /api/v1/agent-tasks/{task_id}/messages` | `listAgentTaskMessages` | 按序号读取补充消息及送达状态 |
| `POST /api/v1/agent-tasks/{task_id}/messages` | `sendAgentTaskMessage` | 向原任务补充信息 |
| `POST /api/v1/agent-tasks/{task_id}/cancel` | `cancelAgentTask` | 明确请求安全取消 |

`AgentTaskPage.items` 是 `AgentTaskSummary`：保留任务合同、`run_id`、`generation`、`revision`、`invocation_id`、`status` 与结果；增加 `pending_message_count` 和 `message_cursor`。`contract.depends_on` 是任务身份引用，`contract.writable_paths` 是明确的文件列表，不表示目录级授权。`succeeded` 表示等待主 Agent 验收，`accepted` 才表示已经验收。

只读返回字段 `managed_by` 区分普通开发协作与服务验证：缺失时按 `coordinator` 处理；`verification` 表示由服务验证流程消费结果，不能据此进入开发任务的待验收队列。此字段不在模型可提交的任务合同中，子 Agent 不能自行提升管理身份。客户端标识“自动验证”，成功返回只显示“检查已完成”，不因此宣称验证结论通过。两种任务的人工消息和明确取消仍由服务端检查当前执行归属及权限。

模型工具的任务摘要同样返回 `managed_by`。`reply_agent_task` 对服务管理的检查拒绝 accept、resume、takeover，并返回 `reason=verification_pipeline_owned`、当前任务身份／修订和可用动作，说明应返回策略或修复证据，由流水线按新快照安排复验。已结束检查的动作提示为 inspect；活动任务仍可等待或明确取消，未知结果仍须核对。消息不会更新固定输入，不能作为重新绑定当前工作区文件的手段。此约束不改变普通开发任务的验收及原负责人恢复。

模块流水线增加 `contract.owner_key` 和只读 `module_inputs`。前者绑定已注册模块的固定负责人，后者记录执行使用的已接受上游版本；不表示新增目录授权。模块负责人使用计划中的模块依赖，不同时混入普通任务 `depends_on`。`Development.module_pipeline` 保存整个开发目标的计划、交付、检查和修复进度。局部交付被接受与整个子任务 accepted 分开；相关工具是模型工具，没有新增 HTTP 操作。详见[模块流水线实现](../../implementation/core-service/module-verification.md)。

消息读取参数为 `cursor >= 0`、`1 <= limit <= 200`，默认分别为 0 和 100。响应包含 `items`、当前页最后序号 `cursor`，以及还有下一页时的 `next_cursor`，否则为 null。消息的 `delivered` 只有在子图检查点确认消费之后才为 true；排队成功不等同于送达，更不等同于完成验收。

发送需要 `If-Match: "<revision>"`、`Idempotency-Key`，以及以下请求体：

```json
{
  "expected_revision": 3,
  "expected_generation": 2,
  "client_message_id": "client-generated-stable-id",
  "kind": "context",
  "content": "Use the agreed keyboard interface."
}
```

`kind` 可为 `clarification`、`context` 或 `guidance`。正文最多 32,768 字符。消息只能补充信息，不能扩大文件范围、授予权限、修改原任务合同或重启已完成工作。网络结果不确定时，客户端保留原请求体和幂等键重试，不重新生成消息身份。

取消使用同样的版本头、幂等键，以及 `expected_revision` 和 `expected_generation`。成功响应表示取消请求已持久化，后续由调度器安全收束；界面不能提前标记为已停止或已验收。已经完成的修改保留，未知副作用仍需要恢复处理。

取消请求和消息排队／送达复用 `subagent.event`，以 `kind=task/message` 区分任务状态/修订与消息累计游标；调用变化使用 `kind=invocation`。普通任务状态流转还保留在持久任务协调日志中。通知会触发客户端刷新，完整分支见[SSE 参考](api-events.md)。Run 的布尔字段 `awaiting_children`：父 Run 等待后台子任务时仍为 `running`，不伪造用户问题，也不提前结束运行。客户端区分此标志与状态不变的心跳，保持活跃耗时、停止和安全模式切换入口。

Studio 通过子 Agent 标签打开对应会话；上下文、轨迹及底部 Token 跟随所打开的 Agent。独立执行详情面板已删除。上表为服务 API 能力，不表示每个监督操作都有独立 UI 按钮。所有客户端请求及事件经 TypeScript 宿主桥接，React 不直接访问服务。

机器契约见[模块化 OpenAPI](openapi/openapi.yaml)及[内聚 JSON](openapi/openapi.json)。当前 rc.87 共 163 个操作、123 条路径、342 个模型。异步调度的收益须用相同任务、模型和验收条件另行度量，接口测试不代表实际提速比例。


## current-8 任务合同

AgentTaskContract 使用必填 title、purpose、task、acceptance_criteria；purpose 为 analysis、implementation、verification。移除 agent/result_format 输入；实现须列精确 writable_paths，其他目的只读。可选 template_ref 和 requested_capabilities 不授予额外权限。AgentDefinition.sub_agents 改为 delegation.enabled/template_refs；六种内置子角色和 delegate_task 已删除。

AgentTask 的 execution_binding 和 command_check 由服务写入，不属于模型可提交合同。Invocation 增加 task_id、title 和 command_check 类型，界面优先显示标题。Development.automatic_repair_limit/automatic_repair_receipts 保存跨验证路径及 Run 的修复预算。current-6 冻结格式不兼容；当前按用户授权在默认开发目录初始化 current-8，不依赖独立 profile，不提供旧格式兼容。详见[通用任务实现](../../implementation/core-service/generic-work-agents.md)及[切换验收](../../verification/core-service/current7-default-full-regression-2026-10-18.md)。

## 模型工具的失败与合同澄清

`get_agent_tasks` 的紧凑工具结果在有错误时包含有界 `failure`（code、message、stage、recovery），不要求主 Agent 从普通 summary 猜测原因。它不是新的 HTTP AgentTask 字段；持久错误继续保存在 `result`。参数纠正耗尽为 `model_tool_arguments_invalid`，没有报告为 `agent_report_missing`，合同矛盾为 `contract_conflict`。

合同矛盾通过原 `report_agent_blocked` 原生中断上报，`questions` 携带两条以上真实引文。`reply_agent_task` 的空 resume 消息不能解除该阻塞；澄清仍使用原任务身份、原负责人和原检查点，未知效果的核对规则不变。自然语言的含义由主 Agent／实现任务 核对，服务不以引文存在替代语义判断。
