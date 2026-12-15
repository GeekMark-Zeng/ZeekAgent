---
status: current
reviewed: 2026-12-15
---

# 工作区任务的执行选项与恢复

`SessionFromMessage`、`TurnCreate` 和 HyperAgent 的 `HyperExecutionPreferences` 可携带 `harness_mode`，取值为 `standard` 或 `sim`。省略时，新任务按工作区、用户、产品默认值解析。`Run.harness_mode` 和 `Run.harness_mode_source` 表示实际选择与来源，历史记录允许缺省。详见[执行辅助策略](../../design/architecture/adaptive-harness.md)。

## 执行与恢复

`execution_mode` 表示 `trusted_local` 或 `isolated` 执行环境。`permission_level` 决定工作区访问边界。验收策略独立设置。跟进与恢复不通过新的草稿覆盖正在执行的任务。

新会话接收首条输入，后续使用 Turn、运行内引导或明确的检查点继续。继续与新建运行不同，不能为解除待核对状态重发完整任务。旧字段不是弃用别名，严格请求模型拒绝未知字段；字段全集由当前机器契约维护。

## 普通请求

本例明确选择极简，继承已配置默认模型。没有可用模型时服务返回配置错误。

```json
{
  "workspace_id": null,
  "execution_mode": "trusted_local",
  "harness_mode": "sim",
  "permission_level": "workspace_full",
  "model_ref": null,
  "input": {
    "content_blocks": [{"type": "text", "text": "Explain the project architecture."}]
  }
}
```

关系判断、文件权限、版本、幂等与恢复条件按各自接口校验。

完整定义见[机器契约](openapi/openapi.json)、[操作目录](operations.md)和[字段目录](api-models.md)。设计与安全边界见[执行架构](../../design/architecture/agent-execution.md)，已删除字段的清单只在[历史归档](../../archive/maintenance/retired-current-sections-2026-10-28.md)追溯。
