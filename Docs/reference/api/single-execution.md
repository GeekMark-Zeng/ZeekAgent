---
status: current
reviewed: 2026-10-28
---

# 单一执行体系的接口约束

会话使用唯一内置主 Agent 与自适应执行体系。公开接口不提供产品模式选择、默认模式或模式交接；模型、权限、执行环境及任务关系是相互独立的配置和准入概念。

## 执行与恢复

`execution_mode` 表示 `trusted_local` 或 `isolated` 执行环境，不决定 Agent 的协作策略。`agent_ref` 仍用于工作流节点等确需引用 Agent 的位置，不构成会话模式选择。

新会话接收首条输入，后续使用 Turn、运行内引导或明确的检查点继续。继续与新建运行不同，不能为解除待核对状态重发完整任务。旧字段不是弃用别名，严格请求模型拒绝未知字段；字段全集由当前机器契约维护。

## 普通请求

下面的请求继承已配置默认模型；没有可用模型仍返回具体配置错误：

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

关系判断、文件权限、版本、幂等与恢复条件按各自接口校验，不因只有一种执行体系而放宽。

完整定义见[机器契约](openapi/openapi.json)、[操作目录](operations.md)和[字段目录](api-models.md)。设计与安全边界见[执行架构](../../design/architecture/agent-execution.md)，已删除字段的清单只在[历史归档](../../archive/maintenance/retired-current-sections-2026-10-28.md)追溯。
