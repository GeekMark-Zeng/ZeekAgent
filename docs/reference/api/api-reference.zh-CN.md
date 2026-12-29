---
status: current
reviewed: 2026-12-29
---

# CoreService HTTP 接口

[English](api-reference.md) · [使用手册](../../README.zh-CN.md)

[操作目录](operations.zh-CN.md) · [字段索引](api-models.zh-CN.md) · [事件流](api-events.zh-CN.md) · [OpenAPI 文件](openapi/README.zh-CN.md)

集成开发建议启动[独立服务](../../guides/core-service.zh-CN.md)。以实际实例地址为准。以下只读请求不会创建任务。

~~~powershell
$base = 'http://127.0.0.1:8765'
Invoke-RestMethod "$base/readyz"
Invoke-RestMethod "$base/api/v1/health"
Invoke-RestMethod "$base/api/v1/capabilities"
$schema = Invoke-RestMethod "$base/openapi.json"
$schema.info
~~~

## 从一次会话查到实际执行

| 想知道什么 | 先查 | 再看 |
| --- | --- | --- |
| 服务能否执行某项操作 | [getCapabilities](operations.zh-CN.md#getcapabilities) | `implemented_operations` 与后端声明 |
| 草稿提交后发生了什么 | [createSessionFromMessage](operations.zh-CN.md#createsessionfrommessage) 或 [createTurn](operations.zh-CN.md#createturn) | [RunAccepted](api-models.zh-CN.md#runaccepted) 的 `run_id`、`generation` 和链接 |
| 窗口占用和来源为什么不同 | [getSessionContextWindow](operations.zh-CN.md#getsessioncontextwindow) | [getSessionContext](operations.zh-CN.md#getsessioncontext) 的 `message_sources`、`instruction_sources` 与版本 |
| 本次用了哪个模式、多少 Token | [getRunMetrics](operations.zh-CN.md#getrunmetrics) | [RunMetrics](api-models.zh-CN.md#runmetrics) 的 `harness_mode`、`activity`、`usage` 和 `partial_usage` |
| 做了哪些改动 | [getRunChanges](operations.zh-CN.md#getrunchanges) | [listCheckpoints](operations.zh-CN.md#listcheckpoints) → [getCheckpointDetails](operations.zh-CN.md#getcheckpointdetails) |
| 协调目标实际派出几张工单 | [getHyperObjective](operations.zh-CN.md#gethyperobjective) | 用 `objective_id` 筛选 [listHyperTasks](operations.zh-CN.md#listhypertasks)，继续查看[工作区汇报](operations.zh-CN.md#listhypertaskreports) |
| 连接中断后怎样续读 | [getRunSnapshot](operations.zh-CN.md#getrunsnapshot) | 按[事件流指南](api-events.zh-CN.md)续读，重连不重发任务 |

新建会话返回 [SessionStarted](api-models.zh-CN.md#sessionstarted)，其中 `run` 字段才是受理回执。对已有会话追加回合时，`createTurn` 直接返回回执。`202` 说明任务已受理，接下来应读取运行状态。

### 只读示例

接上面的 `$base`，只在自己的独立服务上读取一个未归档会话的窗口估计。没有会话时跳过查询。此示例不创建会话、调用模型或修改历史。

~~~powershell
$page = Invoke-RestMethod "$base/api/v1/sessions?limit=1&archived=false"
if ($page.items.Count -gt 0) {
    $sid = [uri]::EscapeDataString($page.items[0].id)
    $window = Invoke-RestMethod "$base/api/v1/sessions/$sid/context/window"
    $window | Select-Object status, context_epoch, context_version, estimated_input_tokens, remaining_tokens
}
~~~

`status` 为 `unavailable` 时先看 `diagnostics`。只有在会话、上下文代次和版本都一致时，才将窗口数据与已观测来源一起展示。具体算法见[上下文架构](../../architecture/context.zh-CN.md)。

## 识别离线复核实例

按[恢复指南](../../guides/recovery.zh-CN.md)启动已核对的候选库，使用进程报告的 `127.0.0.1` 地址和确切端口。此时 `/readyz` 返回 `mode: history-review`，响应头带有 `X-ZeekAgent-Mode: history-review`。读取资源前先看服务能力中的 `implemented_operations`。

复核实例只接受受支持的 GET 请求，请求不能带正文、`If-Match` 或 `Idempotency-Key`。写请求返回 HTTP 403。事件流仅保活，服务不派工。再次离线维护或激活之前，先关闭复核进程。

## 编辑上下文或重放任务

调用 [compressContext](operations.zh-CN.md#compresscontext) 或 [clearContext](operations.zh-CN.md#clearcontext) 时，同时提供 `If-Match` 和 `Idempotency-Key`，并让 `expected_context_version` 与已读版本一致。压缩的 `preview` 和 `apply` 是不同操作。应用时必须引用同一个 `preview_id`。

### 确认重放

使用 `previewResume` 核对所选检查点、文件差异和先前操作。调用 `resumeRun` 并指定 `action=replay` 时，提交该预览的标识、影响摘要、检查点引用、执行代次和版本。创建新执行前，服务再次核实原始输入和任务归属。较早的检查点不能沿用后续答复，也不能提前使用接管后才授予的权限。结果未知的操作需要单独核对。

## 组装请求

| 步骤 | 核对契约 |
| --- | --- |
| 定位操作 | 匹配操作标识、方法、路由和路径参数 |
| 读取资源 | 保留返回的版本和 ETag |
| 提交写入 | 按要求提供 `If-Match` 或 `Idempotency-Key`、当前修订和执行代次 |
| 断线恢复 | 读取当前快照，从快照游标继续 |

同一逻辑请求、相同内容重试时复用幂等键。版本冲突时先读取新状态。超时后先核对已受理操作，再决定是否重新写入。保存请求标识以便诊断。错误详情与重试指引以具体操作的响应定义为准。

服务面向本机单用户。模型凭据应由服务商配置管理。集成测试使用独立数据目录。
