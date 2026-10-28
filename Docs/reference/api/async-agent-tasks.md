---
status: current
reviewed: 2026-10-28
---

# 异步 Agent 任务监督接口

异步任务使用 Development 内持久 `task_id`，与 Run、generation、Invocation 和一次模型请求分别管理。任务合同在准入时冻结，角色文字不能提升权限；恢复不创建替代身份来重做已完成工作。

| 接口 | 操作 ID | 用途 |
|---|---|---|
| `GET /api/v1/developments/{development_id}/agent-tasks` | `listAgentTasks` | 查询开发任务的子任务 |
| `GET /api/v1/agent-tasks/{task_id}/messages` | `listAgentTaskMessages` | 按序号读取消息与送达状态 |
| `POST /api/v1/agent-tasks/{task_id}/messages` | `sendAgentTaskMessage` | 向原任务补充信息 |
| `POST /api/v1/agent-tasks/{task_id}/cancel` | `cancelAgentTask` | 请求安全取消 |

## 合同与状态

`AgentTaskContract` 的必填字段是 `title`、`purpose`、`task`、`acceptance_criteria`。`purpose` 为 analysis、implementation 或 verification；实现声明精确相对 `writable_paths`，其他目的只读。可选 `role_brief` 仅是指导，`requested_capabilities` 与父级授权取交集，不能自授 Shell 或递归委派。

`read_paths` 通过 file/subtree 选择器缩小固定输入，显式范围必须覆盖待写文件，包含新文件；空数组不能伴随写入。`depends_on` 引用声明依赖，`input_artifact_ids` 是经父级准入的不可变输入。正文出现一个产物 ID 不会授予读取权。模块合同的 `owner_key` 和 `module_inputs` 绑定模块负责人及已接收上游版本，不增加目录写权限。

`AgentTaskSummary` 保留合同、Run、代次、修订、调用及结果，消息状态使用 `pending_message_count` 和 `message_cursor`。`succeeded` 只表示执行完成待协调者验收，`accepted` 才表示已接收；不能把工具执行成功直接当作质量通过。

`managed_by=verification` 表示服务托管检查，由对应流水线消费，不进入普通开发待接收队列。该身份不是模型可提交合同；`execution_binding` 和 `command_check` 同样由服务写入。服务托管检查不能通过普通 `reply_agent_task` accept、resume 或 takeover，错误给出原因和可用恢复动作。

## 补充消息与取消

消息查询使用 `cursor >= 0`，limit 默认 100、最大 200；返回当前页最后序号与可选下一页游标。`delivered` 在检查点确认消费后才成立，入队不等于送达或完成。

发送消息需要当前 `If-Match`、稳定 `Idempotency-Key` 及匹配的修订与代次，例如：

```json
{
  "expected_revision": 3,
  "expected_generation": 2,
  "client_message_id": "client-generated-stable-id",
  "kind": "context",
  "content": "Use the agreed keyboard interface."
}
```

`kind` 为 clarification、context 或 guidance，正文最多 32,768 字符。消息不能修改合同、扩大文件范围或重启已完成操作；修订合同使用受控协调工具。网络结果未知时复用原请求身份，先查询而不重复生成消息。

取消按同样的版本、代次和幂等规则请求。接受只说明取消意图已保存，实际安全收束由调度器完成；已完成修改和未知效果保留，界面不能立即标成停止。

## 工具、事件与客户端

模型使用 `get_agent_tasks` / `wait_agent_tasks` 的增量结果和投递游标，公开 HTTP 分页与模型工具投影不是同一个合同。工具失败摘要保留 code、message、stage、recovery；合同矛盾通过真实引文上报，澄清后继续原任务和检查点。

`subagent.event` 的 kind=task/message/invocation 分别通知任务状态、消息游标及调用变化。`awaiting_children` 表示父 Run 等待后台任务，父 Run 仍可能为 running，不能当作用户暂停。消息和事件不授予权限。

Studio 使用标题栏智能体列表切换主 Agent 与子 Agent 会话。上下文窗口保持会话级归属，子 Agent 的轨迹和输出速度按所选 Agent 查询；不再使用子标签或胶囊入口。请求与事件经 TypeScript 宿主桥接。

字段全集以[OpenAPI](openapi/openapi.json)和[模型目录](api-models.md)为准。权限、接收栅栏和回执恢复见[多 Agent 边界](../../implementation/core-service/multi-agent-boundaries.md)，模块与整体质量义务见[执行实现](../../implementation/core-service/single-execution.md)。
