---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 原生云身份获取与刷新

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3am。ProviderDefinition.cloud_identity 显式选择身份来源。认证在独立短生命周期进程内复用官方 SDK；模型进程不接收客户端密钥、私钥或原生登录缓存。核心在获取身份前后校验目标，并在使用凭据引用时重新读取，防止获取期间更换凭据仍发送旧结果。认证进程受本次模型调用超时及最多 30 秒的认证阶段上限约束，取消时回收进程树。

不设置 cloud_identity 时，现有 API Key/外部 Bearer token 行为保持不变。云认证不改变本机 HTTP 客户端访问方式，也不会创建客户端配对、云资源、角色授权或模型部署。

## 模式与配置

| mode | 可用 Provider | 非敏感配置 | credential_ref 的值 |
|---|---|---|---|
| azure_cli | AzureChatOpenAI、AzureAIChatCompletionsModel | 必填 tenant_id；可选 scope、config_path（Azure CLI 配置目录） | 不设置；使用已有 CLI 登录 |
| azure_client_secret | 同上 | 必填 tenant_id/client_id；可选 scope、authority 主机名 | 客户端 secret 字符串 |
| azure_managed_identity | 同上 | 可选 client_id/scope；SDK 读取当前宿主托管身份环境 | 不设置 |
| google_adc | ChatVertexAI、ChatAnthropicVertex | 可选 config_path（ADC JSON）；否则 SDK 使用默认 ADC 来源 | 不设置 |
| google_service_account | 同上 | 无额外必填选项 | 完整 service-account JSON 字符串 |
| aws_profile | ChatBedrock | 可选 profile、config_path（AWS config）、credentials_path；未指定 profile 时使用默认 SDK 凭据链 | 不设置 |
| aws_keys | ChatBedrock | 区域仍由 bedrock.region 指定 | JSON 字符串：access_key_id、secret_access_key，可选 session_token |
| databricks_profile | ChatDatabricks | 可选 profile/config_path；默认 DEFAULT 与现有用户配置文件 | 不设置 |
| databricks_oauth | ChatDatabricks | 必填 client_id | OAuth 客户端 secret 字符串 |

密钥型模式继续通过现有 provider_api_key 类型的系统钥匙环或环境变量引用取得字符串，服务不增加明文或口令存储。profile/ADC/CLI 文件由用户或云工具管理，核心不复制进业务数据库。路径必须是绝对路径或 ~/ 开头，不能随服务工作目录变化。配置字段不适用于当前模式时会拒绝，而非悄悄忽略。

Azure 默认 scope 为 https://cognitiveservices.azure.com/.default，应用密钥默认 authority 为 login.microsoftonline.com，保留官方实例发现验证。托管身份模式也支持固定 Azure Identity SDK 可识别的完整工作负载身份环境（AZURE_AUTHORITY_HOST、AZURE_TENANT_ID、AZURE_CLIENT_ID、AZURE_FEDERATED_TOKEN_FILE）。身份源选择遵循该模式下的原生 SDK，首次交互登录由用户完成，服务不弹出登录窗口。

Google 使用 cloud-platform scope；服务账号模式仅向官方 oauth2.googleapis.com/token 换取 token。ADC 可使用原生用户、服务账号和支持的联合身份来源；模型目标项目和区域仍来自显式 Vertex 配置，不使用 ADC 返回项目替换它们。

AWS 使用官方 Botocore SigV4Auth 对实际请求字节签名，区域固定为 bedrock.region，服务固定 bedrock。凭据链可刷新短期凭据/角色，命名 profile 显式选择；默认链继承选定的标准 AWS 身份环境变量。每个请求重新获取有效凭据与签名，不把 access key 当 Bearer 发送。

Databricks 固定已配置工作区 origin；原生 Config 获取 OAuth 或 profile 认证头，不探测其它工作区/账号。OAuth discovery 固定在该工作区的 /oidc/.well-known/oauth-authorization-server，token 端点必须同源；显式和隐式默认端口视为同源。profile 指向其它工作区会被拒绝。SDK 的自动工作区元数据探测被关闭。

## 身份运行环境

认证使用已安装的隔离 SDK 环境：Azure 对应 azureaichatcompletionsmodel，Google 对应当前 Vertex 环境，AWS 对应 chatbedrock，Databricks 对应 chatdatabricks。可设置 cloud_identity.sdk_runtime_ref；省略时复用该 Provider 的 SDK 环境。

AzureChatOpenAI 的主协议由核心实现，没有推理 SDK 引用，因此必须额外填写 cloud_identity.sdk_runtime_ref，使用 `zeekagent provider-runtime install azureaichatcompletionsmodel` 返回的引用。其他类型如要显式指定认证环境，使用相应标准认证环境的引用。

固定并验证 azure-identity 1.25.3、google-auth 2.58.0、Botocore 1.43.94、databricks-sdk 0.139.0。已有运行环境引用没有变化。首次安装下载这些依赖，服务启动不自动安装。

认证 SDK 在认证进程内执行必要的登录缓存、身份元数据、STS/OAuth 请求；模型 HTTP 仍走核心受控通道。默认凭据链/profile 属于受信任的本机身份配置，可以使用其原生 CLI/credential_process 机制，均受拥有该进程的取消和超时边界约束。认证进程只继承与选定来源有关的身份变量；模型进程继续使用隔离环境。配置来源被固定，临时凭据值可以动态刷新。

## 验证与人工验收

50 项针对性测试通过：11 项已安装 SDK 的认证/刷新/默认端口场景（HTTP 与 CLI 使用可控替身）、3 项核心真实模型通道的 Bearer/SigV4/轮换场景、12 项 API/配置约束、22 项目录契约回归和 2 项 OCI profile 回归。真实账号授权、网络、SSO 首次登录与真实托管身份环境仍按 [UA05](../../verification/core-service/user-acceptance.md)验收。

API rc.67 新增 CloudIdentityOptions / ProviderDefinition.cloud_identity，Schema 312 → 313；151 操作/113 路径不变。严格字段客户端需更新；旧配置省略新字段保持兼容。OCI config_file 同步拒绝普通相对路径，升级前改为绝对路径或 ~/ 路径，详见迁移记录。

依据固定 SDK 源码与官方 [Azure Identity](https://learn.microsoft.com/en-us/python/api/azure-identity/azure.identity.clientsecretcredential?view=azure-python)、[Google Auth](https://google-auth.readthedocs.io/en/latest/reference/google.auth.html)、[Databricks Unified Auth](https://docs.databricks.com/aws/en/dev-tools/auth/unified-auth)。
