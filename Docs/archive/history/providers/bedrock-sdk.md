---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Bedrock Converse 接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3ah。`ChatBedrock` 通过其原生 Converse 模式接入，固定 `langchain-aws 1.7.6`、Boto3/Botocore 1.43.94 和消息转换版本。46 包 Windows x64/Python 3.12 完整哈希锁已实际安装。

配置 `integration_id=chatbedrock`、`protocol=bedrock_converse`、已安装 `sdk_runtime_ref`、明确 Bedrock Runtime 根地址与 `bedrock.region`。例如根地址可为 `https://bedrock-runtime.us-east-1.amazonaws.com`。凭据引用指向 Bedrock API Key，核心逐请求注入 Bearer，worker 只得到占位值；此模式不是 AWS access key / secret key 的 SigV4 模式。自动 AWS 凭据、角色/短期身份获取仍独立跟踪。

Profile.name 可为模型 ID 或 ARN，原生 Boto 执行 `POST /model/{modelId}/converse-stream`。不自动创建控制平面客户端，不隐式查询 inference profile。对于不能从 ID 得知基础模型的不透明 profile，可设置 `bedrock.base_model_id` 提示，用于原生思考字段映射，不触发额外网络请求。提示属于整份 Provider 配置，多个不透明 profile 若需要不同提示可配置不同 Provider。区域、提示和端点均参与激活与运行冻结。

复用原生工具/图片/Schema 转换、请求序列化及 AWS 二进制事件流解码；仅替换 HTTP 传输为核心拥有的通道。同步读取位于原生异步回退线程，取消会收束请求和 worker。测试使用真实 Boto 解码包含 CRC 的事件流，不用 SSE 冒充 AWS wire format。

原生类对未知模型名的非流式回退不作为能力硬限制；显式启用 ConverseStream 并按用户 Profile 决定工具和图片资格。思考强度使用原生已知模型映射，未知模型透传 reasoning_effort 扩展，不静默忽略。输出上限始终保留；若模型的某种思考模式不接受该上限，由真实 API 返回错误，不偷偷放开限制。结构化结果使用原生 outputConfig.textFormat，工具 Schema 和参数保持原样。

公开思考通过原生标准块转换；用量从实际 metadata 事件读取，缺失、非法、矛盾计数保持未知，重复相同计数只结算一次。没有 messageStop 的流不能成为成功回答。Boto 返回的 HTTP 状态转为服务已有错误分类，供应商私有错误正文不写入公开错误信息。

当前推理接入不同时获得管理目录权限，模型发现返回 422 model_capability_unsupported，用户显式配置模型 ID。真实账户、区域权限、远端模型能力与其他平台见[用户验收](../../verification/core-service/user-acceptance.md)。

API rc.62 新增 BedrockOptions、ProviderDefinition.bedrock 与 bedrock_converse 协议，Schema 307 → 308；151 操作/113 路径不变。严格字段/枚举客户端须更新生成代码后使用新接入或读取目录；旧类型省略新字段后的序列化和激活摘要保持不变，无数据库迁移。

已验证原生二进制流、明确认证、图片、工具两轮、Schema、公开思考、实际/未知用量、取消、中断、ARN/显式基础模型提示、HTTP 错误和 Run/Context。依据固定 SDK 源码及官方 [Bedrock API Key](https://docs.aws.amazon.com/en_us/bedrock/latest/userguide/api-keys-use.html)、[ConverseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html)、[结构化输出](https://docs.aws.amazon.com/bedrock/latest/userguide/structured-output.html)。本机模拟验证不代表真实云账号验收通过。


2026-09-16 后续更新：本页记录初始明确端点接入阶段；自动身份获取与刷新已由 [I07m3am](cloud-identity.md) 完成。当前 V1 继续使用明确推理端点，模型管理目录、项目连接发现和部署不由身份配置自动开启。
