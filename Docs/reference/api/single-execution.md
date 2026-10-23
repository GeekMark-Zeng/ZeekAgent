---
status: current
reviewed: 2026-10-23
---

# 唯一执行体系的 API 与数据变更

适用版本：OpenAPI `1.0.0-rc.90`、开发数据库 `current-10`。ZeekAgent 使用唯一主 Agent，不再接收或返回 Build/UltraBuild 模式配置。

## 2026-10-23 上下文契约调整

`ContextSettings` 删除 `recent_turns` 和 `fact_boundary_turns`；公开修改请求拒绝这两个旧字段，已保存配置与冻结快照在读取时忽略退休字段。新增 `ModelProfile.context_window_kind`，默认 `shared`，只有明确独立输入容量才使用 `input`。`SessionContextWindow` 新增输入容量、误差余量、预计增长、整理建议和窗口类型；整理点与物理容量分开，不表示账单或任务额度。本次不变更数据库表结构。详见[实现说明](../../implementation/core-service/context-compression.md)及生成字段目录。

## 删除的操作

| 旧操作 | 处理 |
|---|---|
| `POST /api/v1/runs/{run_id}/switch-mode` | 删除 |
| `GET /api/v1/runs/{run_id}/mode-switch` | 删除 |
| `/build` 命令 | 从命令类型、目录与执行器删除 |

继续原任务使用原有检查点继续入口；重新执行仍是另一种操作。不存在通过模式切换恢复任务的路径。

## 删除的字段和模型

| 资源/请求 | 删除字段 |
|---|---|
| 会话、会话创建/修改、首条消息创建 | `mode` |
| 回合创建、回合重新执行、运行 | `mode` |
| 运行 | `handoff_source_run_id` |
| 主 Agent 定义 | `collaboration_mode` |
| 服务设置、设置修改、工作区配置修改 | `default_agent` |
| 开发目标 | `mode` |
| 内部冻结配置 | `mode`、`collaboration_mode`、`handoff_source_run_id`、`handoff_context` |

`RunModeSwitch`、`ModeSwitch` 模型删除。旧字段不是弃用别名，严格请求模型将其当作额外字段拒绝。

`execution_mode` 保留：它指定 `trusted_local` 或 `isolated` 执行环境。`agent_ref` 保留在工作流节点和任务来源等确实需要引用 Agent 的地方，不构成会话模式选择。

## 普通请求

新建会话并接收第一条消息：

```json
{
  "workspace_id": null,
  "execution_mode": "trusted_local",
  "permission_level": "workspace_full",
  "model_ref": null,
  "input": {
    "content_blocks": [{"type": "text", "text": "Explain the project architecture."}]
  }
}
```

这表示使用已配置的默认模型；没有可用模型时仍返回模型配置错误，不伪造可运行状态。新任务的关系判断、队列动作、权限与版本前置条件按原接口保留。

完整字段及 HTTP 约束以[机器契约](openapi/openapi.json)、[操作目录](operations.md)和[模型目录](api-models.md)为准。[架构设计](../../design/architecture/agent-execution.md)和[实现说明](../../implementation/core-service/single-execution.md)说明安全与恢复边界。
