---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# API 契约阶段验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [任务清单](../../history/core-service/implementation.md) · [发布计划](../../history/core-service/features/delivery-plan.md)

当前设计为 OpenAPI 3.1.0 / API rc.43，共 149 个操作、111 条路径、300 个模型。运行时继续由 FastAPI 的原生模型生成规范；服务只补充传输层保证的响应头，不用设计文件替换真实运行时 Schema。

## 已完成范围

| 阶段 | 验收内容 | 发现及修复 |
|---|---|---|
| I26d | 所有操作的路径、方法、operationId、参数及必填标记、请求正文必填/媒体类型、成功状态码/媒体类型 | MCP session_id 筛选被忽略；四个修改操作缺失幂等头说明 |
| I26e | 209 个同名模型的已输出字段及共有字段基础 JSON 类型；12 个可省略字段的 null 边界；能力与共用 HTTP 错误/下载头 | 工作流能力返回空；Git diagnostics 未声明；运行时把非空字段标成 nullable；部分输入实际错误接受 null/时间戳；405 丢 Allow；浏览器无法读取下载元数据 |
| I26f | 三协议工具参数流、部分消息快照、双客户端问题/审批、重启/过期恢复及主子执行归属 | tool_call.delta 没有生产路径；关闭直接取消业务收尾。详见 [SSE 恢复](../../history/core-service/features/sse-recovery.md) |
| I26g1 | 122 项需求证据对应、Gist/Git 核对 result 的条件语义和恢复 | 无效 result 被接受为永久 succeeded；前移现有模型/冻结范围校验，422 后仍可修正并恢复。见 [操作核对](../../history/core-service/features/operations.md)及[台账](acceptance-ledger.md) |

共享字段检查允许设计保留尚未返回的可选字段，例如通用 ValidationResult 的可选扩展。它不把缺省扩展伪装成实际能力，也不要求服务返回没有依据的空数据来填满设计表。

## 字段行为

- `CatalogItem.qualified_name/source`、`Workflow.template_document`：没有值时省略，运行时输出 Schema 不再声称会返回 null。
- `CommandExecute.expected_version`、`ContextCompression.preview_id`、`DebugUpdate.values/node_id`、`GitOperationCreate.remote/message`：原有业务校验已拒绝显式 null，本次让导出的 Schema 表达相同约束，不改变既有存储或正常输入。
- `SkillValidation.directory_name`：省略时不检查目录名，显式 null 返回 422；实际目录名不匹配仍返回 valid=false 及诊断。
- OAuth 的 refresh_token、expires_at：公共 JSON 可以省略，不能传 null；expires_at 必须是带时区的字符串。数字时间戳、无时区时间在写入钥匙环或密文之前拒绝。原生 OAuth 内部仍可表示未知到期/刷新信息，已有密文正文格式不变。
- Git 结果保留真实 diagnostics，规范及字段表补全该字段。

## HTTP 行为

`GET /capabilities` 在执行器启用时报告 agent、branch、approval、mcp_tool、subgraph，未配置具体 Provider/MCP 不改变服务支持的节点种类；运行依赖及权限仍逐次校验。禁用执行器时节点列表及执行后端为空。

统一错误正文继续使用 ErrorResponse，不回显凭据输入或异常内部内容。405 保留框架路由器提供的 Allow。所有实际响应及运行时 OpenAPI 均包含 X-Request-ID 约定；CORS 只对获准 Origin 暴露实际返回的版本、位置、请求身份、重试、文件名及 Range 元数据。

## 仍需验收

本阶段不等于 299 个模型的所有语义均已穷尽。不同命名的模型投影、复杂联合/跨字段条件、动态工具与工作流输入、全部 SSE 载荷及崩溃重连组合，仍需按需求和执行路径核验。完整需求矩阵的 122 个稳定 ID 也须分别确认 V1 覆盖、已接受的 V2 边界及实际证据。

真实 Provider、外部 OAuth/MCP、Gist、搜索服务、Docker 以及 Windows/macOS/Linux 实际安装运行保持独立验收。三平台静态类型检查不作为三平台运行证据；通过 Schema 校验也不作为外部副作用已经验证的证据。每阶段完成后的剩余工作估算记录在[发布计划](../../history/core-service/features/delivery-plan.md)，实际测试记录见[实施记录](../../history/core-service/implementation.md)。
