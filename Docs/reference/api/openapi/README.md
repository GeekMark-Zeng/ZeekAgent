---
status: current
reviewed: 2026-10-16
---

# OpenAPI 规范与生成入口

当前规范为 OpenAPI 3.1.0，API 版本 **1.0.0-rc.85**：163 个业务操作、123 条路径、340 个模型。本轮移除累计运行时限字段 Limits.run_active_seconds，不新增 HTTP 操作或模型，版本号保持不变；同步更新严格客户端契约。包版本和 API 版本独立；历史 rc 数量、发布验证和迁移记录见[接口变更历史](../breaking-changes.md)，不能据此判断当前支持旧格式。

| 文件 | 用途 |
|---|---|
| [openapi.yaml](openapi.yaml) | 模块化规范入口，引用 paths/schemas |
| [openapi.json](openapi.json) | 引用内聚的单文件规范 |
| [paths/](paths/) | 按业务模块拆分的接口 |
| [schemas/](schemas/) | 按领域拆分的模型 |
| [操作目录](../operations.md) | 从机器规范生成的全部操作及稳定锚点 |
| [字段参考](../api-models.md) | 从同一规范生成的全部模型、字段、默认值及约束 |
| [调用规则](../api-reference.md) | 版本、幂等、分页、错误与恢复 |
| [SSE](../api-events.md) | 流式格式和事件语义，包含已发现的契约边界 |
| [原验证报告](validation-report.md) | 有日期的历史证据 |

JSON/YAML 是同版规范，契约测试检查内容和服务路由约束。运行时 `/openapi.json` 来自 FastAPI，不应将任意一份历史规范称为当前运行导出。规范核验不能单独证明所有事件生产点、外部 SDK 或真实模型均已验收；已知事件载荷差异见 SSE 页面。

上传单文件使用 JSON；加载模块化 YAML 时保留引用目录。服务本机 API 没有全局 Bearer 认证：Provider/MCP/OAuth 的凭据字段不能当成本机服务 token。SSE 是 `text/event-stream` 文本，`x-json-event-schema` 指向 data 对象，并非 OpenAPI 原生逐项流校验。

## 维护与验证

在仓库根目录核对 API；在 StudioClient 生成并检查契约、字段和操作目录：

```powershell
Push-Location CoreService
try {
    .venv/Scripts/python.exe -m pytest tests/compatibility/test_api_inventory.py tests/compatibility/test_openapi_bundle.py -q
} finally {
    Pop-Location
}
Push-Location StudioClient
try {
    npm run contracts
    npm run check:contracts
    npm run docs:index
    npm run check:docs
} finally {
    Pop-Location
}
```

字段和操作目录只维护生成结果，不能手改来掩盖漂移。人工说明中的原始解释保留在[历史字段手册](../../../history/contracts/api-models-annotated.md)，后续以当前规范和源码为准。

开发环境的 openapi-spec-validator 可直接校验 JSON/YAML 格式；标准校验通过不等于实现已经兑现每项语义。本目录未重跑真实账号或跨平台验收。当前使用入口见[文档中心](../../../README.md)。
