---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# OCI 原生推理与独立签名

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3aj。ChatOCIGenerativeAI 映射到原生 ChatOCIGenAI；ChatOCIModelDeployment 使用原生部署消息转换。固定 langchain-oci 0.3.2、OCI SDK 2.186.0、langchain-openai 1.6.2 和 httpx-sse 0.4.3，两份 Windows x64/Python 3.12 的 67 包哈希锁已安装。

配置 integration_id=chatocigenerativeai、protocol=oci_chat，base_url 为推理服务根；服务固定调用 /20231130/actions/chat。oci.compartment_id 明确指定租户内隔离区，oci.dialect 选择 generic（默认）、cohere、google、openai 或 meta 的原生消息格式。自定义模型名、图片与工具能力依用户 Profile，目录中的静态能力声明不作为硬限制。

部署模式为 integration_id=chatocimodeldeployment、protocol=oci_deployment，base_url 填部署根（不要包含末尾 /predict）；固定向 /predict 发送请求，并由核心固定 route=/v1/chat/completions。Profile.name 为部署服务使用的模型名称。compartment_id 在配置中保留作为目标身份，不自动发起管理查询。

oci.auth_mode 支持三种明确选择：

- api_key：credential_ref 指向系统钥匙环或环境变量中的 JSON，包含 tenancy、user、fingerprint、private_key（PEM），可选 pass_phrase。
- security_token：同样使用 JSON 凭据，包含 token、private_key，可选 pass_phrase。令牌过期会返回认证失败；此模式不冒充自动登录刷新。
- profile：必须给出 oci.config_file，可选 profile（默认 DEFAULT），不能同时设置 credential_ref。文件来自用户已有 OCI 配置；按 profile 读取其 API Key 或 security_token_file/key_file，每次签名重新读取，可接收用户 CLI 刷新的材料。服务不创建或明文保存这些外部文件。

认证进程复用已锁定环境内的官方 OCI Signer，只接收认证选项、待签字节和必要头部，不构建模型。模型推理进程不接收私钥。核心在签名前和签名后校验目标，凭据引用在签名后再次读取以识别轮换；实际发送的字节与签名对象一致。临时进程由服务统一取消、超时和回收。配置文件、profile、模式、compartment 与 dialect 均参与目标激活和运行冻结。

推理使用原生消息/工具/Schema 转换和流事件解释；跳过原生隐式认证初始化，不额外安装 ADS 的数据科学工具链。generic 工具 Schema 保留用户字段和约束。思考强度通过原生协议字段传入；公开思考和完整用量来自实际响应，未知用量不记作零。缺少完成事件的流明确失败。对受控 HTTP 错误不执行 SDK 的隐式改参重试。

推理凭据不自动授予模型管理目录访问。显式模型发现返回 422 model_capability_unsupported，请手动配置模型 ID。真实模型、租户权限、区域和其他系统按[用户验收](../../verification/core-service/user-acceptance.md)执行。

已通过 48 项针对性测试：18 项原生图片/工具两轮、独立签名验签、API Key/安全令牌/显式 profile、错误、中断和 Schema 场景，8 项配置/API 场景，22 项目录契约回归。ruff/mypy 通过；没有把本机模拟称为真实 OCI 账号验收。

API rc.64 新增 OCIOptions、ProviderDefinition.oci、oci_chat/oci_deployment 两个协议；310 Schema，151 操作/113 路径不变。严格字段/枚举客户端需更新，旧配置省略新字段保持兼容，无数据库迁移。

依据固定 SDK 源码、[官方签名接口](https://docs.oracle.com/en-us/iaas/tools/python/latest/api/signing.html)和[Generative AI 推理接口](https://docs.oracle.com/en-us/iaas/tools/python/latest/api/generative_ai_inference/client/oci.generative_ai_inference.GenerativeAiInferenceClient.html)。
