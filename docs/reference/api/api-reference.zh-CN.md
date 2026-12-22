---
status: current
reviewed: 2026-12-22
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

### 识别离线复核实例

按[恢复指南](../../guides/recovery.zh-CN.md)启动已核对的候选库，使用进程报告的 `127.0.0.1` 地址和确切端口。此时 `/readyz` 返回 `mode: history-review`，响应头带有 `X-ZeekAgent-Mode: history-review`。读取资源前先看服务能力中的 `implemented_operations`。

复核实例只接受受支持的 GET 请求，请求不能带正文、`If-Match` 或 `Idempotency-Key`。写请求返回 HTTP 403。事件流仅保活，服务不派工。再次离线维护或激活之前，先关闭复核进程。

### 确认重放

使用 `previewResume` 核对所选检查点、文件差异和先前操作。调用 `resumeRun` 并指定 `action=replay` 时，提交该预览的标识、影响摘要、检查点引用、执行代次和版本。创建新执行前，服务再次核实原始输入和任务归属。较早的检查点不能沿用后续答复，也不能提前使用接管后才授予的权限。结果未知的操作需要单独核对。

### 组装请求

| 步骤 | 核对契约 |
| --- | --- |
| 定位操作 | 匹配操作标识、方法、路由和路径参数 |
| 读取资源 | 保留返回的版本和 ETag |
| 提交写入 | 按要求提供 `If-Match` 或 `Idempotency-Key`、当前修订和执行代次 |
| 断线恢复 | 读取当前快照，从快照游标继续 |

同一逻辑请求、相同内容重试时复用幂等键。版本冲突时先读取新状态。超时后先核对已受理操作，再决定是否重新写入。保存请求标识以便诊断。错误详情与重试指引以具体操作的响应定义为准。

服务面向本机单用户。模型凭据应由服务商配置管理。集成测试使用独立数据目录。
