---
status: current
reviewed: 2026-12-19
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

### 组装请求

| 步骤 | 核对契约 |
| --- | --- |
| 定位操作 | 匹配操作标识、方法、路由和路径参数 |
| 读取资源 | 保留返回的版本和 ETag |
| 提交写入 | 按要求提供 `If-Match` 或 `Idempotency-Key`、当前修订和执行代次 |
| 断线恢复 | 读取当前快照，从快照游标继续 |

同一逻辑请求、相同内容重试时复用幂等键。版本冲突时先读取新状态。超时后先核对已受理操作，再决定是否重新写入。保存请求标识以便诊断。错误详情与重试指引以具体操作的响应定义为准。

服务面向本机单用户。模型凭据应由服务商配置管理。集成测试使用独立数据目录。
