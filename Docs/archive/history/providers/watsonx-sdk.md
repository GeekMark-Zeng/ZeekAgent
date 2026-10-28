---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Watsonx 原生接入与 IAM 认证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3ai。固定 langchain-ibm 1.1.0、ibm-watsonx-ai 1.7.2，54 个运行依赖与 setuptools/wheel 两个构建依赖已实际安装。三个 IBM COS 包只有源码分发，使用显式 SDK 1.1 哈希锁和独立构建环境，详见[源码依赖](../core-service/features/source-builds.md)。

配置 integration_id=chatwatsonx、protocol=watsonx_chat、已安装 sdk_runtime_ref 与明确 base_url。watsonx.api_version 为真实 API 日期版本，project_id 和 space_id 必须且只能选一个；mode 默认为 foundation，可选 deployment。基础模型名称放在请求正文，部署名称为单个路径段。所有选项参与目标激活和运行冻结。

watsonx.auth_mode 默认为 iam_api_key：credential_ref 指向系统钥匙环或环境变量 API Key，核心向明确的 iam_url 换取短期 token；默认发行地址为 https://iam.cloud.ibm.com/identity/token。token 仅在当前受控客户端内缓存，提前 30 秒刷新，密钥轮换重新换取；换取后再次校验目标和凭据，模型 worker 不获得 API Key。也可配置 bearer，直接使用已有 token，不把它误当成 API Key。IAM 禁止重定向，错误脱敏，响应上限 64 KiB。没有配置凭据时 IAM 模式明确失败。

基础模型调用 /ml/v1/text/chat_stream；部署调用 /ml/v1/deployments/{id}/text/chat_stream，版本写入查询参数。复用原生 LangChain 消息与工具转换、IBM payload/SSE 帮助方法，替换 SDK 自动初始化和网络重试，避免隐式项目探测及未授权管理调用。图片和工具资格依用户模型 Profile；思考强度传入 reasoning_effort，输出上限使用 max_completion_tokens。工具回到核心执行，不在 SDK 内自行执行。未收到结束标记的流不能记作成功，未知用量不伪造为零。

基础模型的显式发现操作读取 /ml/v1/foundation_model_specs 并安全分页，返回名称与标签；不会推测图片、工具或上下文能力，也不会改写执行 Profile。部署目录需要不同管理权限，本接入返回 422 model_capability_unsupported，用户手动配置部署 ID。

已通过 54 项针对性测试：14 项原生工具/图片/强度/错误/分页场景、8 项 IAM 场景、10 项配置/API 场景与 22 项目录契约回归。ruff/mypy 通过。实际云账号、模型端能力和跨平台环境列入[用户验收](../../verification/core-service/user-acceptance.md)，没有把模拟结果当作云服务实测。

API rc.63 新增 WatsonxOptions、ProviderDefinition.watsonx、watsonx_chat 协议，Schema 总数 309，151 操作/113 路径不变。严格字段或枚举客户端应重新生成模型；旧配置省略新字段保持兼容，没有数据库迁移。

依据固定依赖源码及 [IBM Watsonx API](https://cloud.ibm.com/docs/apis/watsonx-ai)、[工具调用文档](https://dataplatform.cloud.ibm.com/docs/content/wsj/analyze-data/fm-api-chat-tools.html?audience=wdp&context=wx)。
