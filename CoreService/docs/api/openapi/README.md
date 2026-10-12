# OpenAPI 规范目录

[返回文档总索引](../../README.md)

规范版本：OpenAPI 3.1.0；API 版本：1.0.0-rc.81。当前为完整的 V1 设计规范，尚不是从运行中的 FastAPI 服务导出的结果。

rc.81 移除消息固定接口与模型，当前契约为160操作、120路径、324模型。服务端固定存储和特殊上下文分支一并删除；数据库 current-3 使用干净数据目录，无迁移兼容。

rc.80新增 `UserInput.selected_skill_ids` 和会话上下文历史增量读取，当时契约为162操作、121路径、326模型。技能选择由服务端加载冻结正文，沿用当前权限和来源校验；上下文历史复用已有来源记录，不增加完整提示词存储。客户端与内置服务同步更新，不引入旧协议转换或数据库迁移。

rc.79新增子任务列表、定向补充消息、送达状态及安全取消，父图等待仍保持活动状态；当前契约为 161 操作、120 路径、325 模型。字段、幂等和版本语义见[异步任务监督](../async-agent-tasks.md)与[任务及模式接口](../build-modes.md)。

当前 `AgentDefinition.collaboration_mode` 使用 none / ultrabuild / deepbuild，默认 none；会话默认模式为 deepbuild。模型配置要求完整上下文窗口，会话权限直接指定，开发数据库仅支持当前格式。详见[发布前清理说明](../../implementation/pre-release-cleanup.md)。

rc.75 新增会话 reasoning_effort，可在首轮指定或版本化更新，null 恢复模型默认；只影响之后接受的新轮次。见[会话模型设置](../../implementation/session-model-settings.md)。

rc.74 新增会话 permission_level，支持运行中即时修改；见[会话权限](../../implementation/session-permissions.md)与[兼容记录](../breaking-changes.md)。

rc.73 改为直接工作区执行，WorkingCopy新增storage_mode；分叉共享当前文件，新任务不再应用变更。见[实施说明](../../implementation/direct-workspace.md)。

rc.72 将 `PipelineSettings.intent_max_output_tokens` 改为可空正整数，默认 null 继承模型输出配置，移除额外 4096 上限；154 操作/114 路径/316 Schema 不变。显式配置和已接受 Run 不自动变更，见[兼容性记录](../breaking-changes.md)。

rc.70 新增工作区/会话 DELETE、工作区归档、维护列表与 session_delete Job；154 操作/114 路径/316 Schema。字段、枚举、分页失效和数据库升级影响见[兼容性记录](../breaking-changes.md)。

rc.62 新增 BedrockOptions、ProviderDefinition.bedrock 与 bedrock_converse 协议；151 操作/113 路径不变，308 Schema。区域和基础模型提示参与冻结与激活，严格客户端需升级，见[兼容性记录](../breaking-changes.md)。

rc.61 新增 VertexOptions、ProviderDefinition.vertex 和 google_vertex/anthropic_vertex 协议；151 操作/113 路径不变，307 Schema。项目/区域参与冻结与激活，严格客户端需升级，见[兼容性记录](../breaking-changes.md)。

rc.60 新增 kinetica_sql 协议与原生 SQLAssist 生成接入；151 操作/113 路径/306 Schema 不变。严格枚举客户端应升级，参见[兼容性记录](../breaking-changes.md)。

rc.59 新增 runpod_jobs 协议与原生队列接入；151 操作/113 路径/306 Schema 不变。Profile.name 指定部署 endpoint ID，严格枚举客户端应升级，见[兼容性记录](../breaking-changes.md)。

rc.58 新增 contextual_generate 协议，接通 Contextual Generate；151 操作/113 路径/306 Schema 不变。严格枚举客户端应更新类型，模型发现返回明确不支持，参见[兼容性记录](../breaking-changes.md)。

rc.57 新增 AbsoOptions 与 ProviderDefinition.abso，要求明确双模型路由；151 操作/113 路径不变，306 Schema。旧配置可省略新字段，严格客户端使用新类型前更新生成代码，见[兼容性记录](../breaking-changes.md)。

rc.56 新增 CloudflareOptions 和 ProviderDefinition.cloudflare；151 操作/113 路径不变，305 Schema。新类型与严格客户端迁移见[兼容性记录](../breaking-changes.md)。

rc.55 新增 cohere_chat 协议枚举；151 个操作、113 条路径、304 个 Schema 不变。严格枚举客户端必须更新，包括目录读取，见[兼容性记录](../breaking-changes.md)。

rc.54 新增 ShroudOptions 和 ProviderDefinition.shroud；151 个操作、113 条路径、304 个 Schema。旧配置省略字段保持兼容，新网关类型的条件约束与迁移见[兼容性记录](../breaking-changes.md)。

| 文件 | 用途 |
|---|---|
| [openapi.yaml](openapi.yaml) | 主入口，按模块引用路径与 schema |
| [openapi.json](openapi.json) | 引用已内聚的单文件，便于导入工具或分发 |
| [paths/](paths/) | 按业务模块拆分的 Path Item 定义 |
| [schemas/](schemas/) | 按数据领域拆分的 schema；较大模块按完整模型边界分片 |
| [API 参考](../api-reference.md) | 人工阅读的 API 参考、参数、响应与调用规则 |
| [数据模型](../api-models.md) | 完整字段、联合类型及条件约束 |
| [SSE 事件](../api-events.md) | SSE wire format、事件和重连语义 |
| [validation-report.md](validation-report.md) | 本次验证结果与限制 |

需要上传单个文件时使用 `openapi.json`；支持相对 `$ref` 的工具可以直接加载 `openapi.yaml` 及本目录。不能只上传根 YAML 而遗漏引用文件。

模块化 YAML 是便于维护的源规范，JSON 是同版本分发副本；两者本次已逐项比较一致。修改接口后应同步机器规范、字段/事件文档与运行契约，并重新验证引用和示例。没有把一次性文档生成/验证脚本留在仓库中。

SSE 的媒体类型是 `text/event-stream`。OpenAPI 3.1 用 string 描述整段 wire stream，通过 `x-json-event-schema` 指向单个 JSON data 事件的 schema；这个扩展不是 OpenAPI 的原生流式 item 校验能力。

本机 API 不配置 security scheme。外部 Provider/MCP/GitHub 的凭据及 OAuth 配置体不能被导入工具误当成本机 API 的全局 Bearer token。

可在独立验证环境安装 `openapi-spec-validator`，从仓库根目录复现标准校验：

```text
python -m openapi_spec_validator CoreService/docs/api/openapi/openapi.yaml
python -m openapi_spec_validator CoreService/docs/api/openapi/openapi.json
```

本规范采用的多文件引用、Schema Object、联合/条件类型与 SSE 字符串表示遵循 [OpenAPI 3.1.0](https://spec.openapis.org/oas/v3.1.0.html)。实际使用的验证器见 [openapi-spec-validator](https://openapi-spec-validator.readthedocs.io/en/latest/)。


2026-09-16 I07m3am：原生云身份获取与刷新完成；50 项针对性验证通过。API rc.67，151 操作/113 路径/313 Schema；83 项目录接入不变。真实账号与托管环境验收交由用户执行，最终完整回归和发布包检查继续。


2026-09-18 ST：POST sessions 必须提交首条 input，标题由 LangChain 模型生成，201 改为 SessionStarted；移除 SessionCreate，新增 SessionFromMessage/SessionStarted。151 操作、113 路径、314 Schema。旧创建方式不可用，详见[破坏性变更](../breaking-changes.md#rc67--rc68首条消息创建会话)。

2026-09-19 STA：首轮优先、后台 session_title Job；SessionStarted 新增 title_job_id，title_usage 的初始值改为 unavailable。152 操作/114 路径/315 Schema，客户端迁移见[兼容性记录](../breaking-changes.md#rc68--rc69首轮优先与异步标题)。

rc.76 新增目录状态查询及版本化重新关联；156 操作、116 路径、318 模型。失效目录保留历史、拒绝新执行；无数据库迁移。见[目录状态与关联](../../implementation/workspace-availability.md)。
