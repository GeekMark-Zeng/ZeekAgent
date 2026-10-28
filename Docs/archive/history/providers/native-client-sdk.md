---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Apertis、Amazon Nova 与 Sarvam 原生客户端接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [当前能力](../../overview/current-capabilities.md) · [SDK 安装](sdk-runtimes.md) · [实施记录](../core-service/implementation.md)

I07m3j 接入三种使用独立客户端契约的原生模型。目录修订 2026-09-14.7，当前 **48 available / 35 pending**、37 个 SDK worker、51 种条目/协议组合；登记、可执行、本机就绪和真实账号验收分别判断。

## 安装与端点

| integration_id | 原生集成包 | 底层 SDK | Windows 锁内 wheel 数 | base_url 示例 |
|---|---|---|---|---|
| apertis | langchain-apertis 0.2.0 | apertis 0.3.0 | 35 | https://api.apertis.ai/v1 |
| chatamazonnova | langchain-amazon-nova 1.0.1 | openai 2.54.0 | 38 | https://api.nova.amazon.com/v1 |
| chatsarvam | langchain-sarvamcloud 0.1.2 | sarvamai 0.1.33 | 35 | https://api.sarvam.ai |

三份 Windows x64 / Python 3.12 完整哈希锁已实际安装，均使用独立 langchain-core 1.6.3。核心 LangGraph/LangChain、uv.lock/requirements.lock.txt 不变；SDK 和较大依赖仍在安装时下载，核心 wheel 仅携带桥接和锁，不下载模型权重。

```powershell
zeekagent provider-runtime validate apertis
zeekagent provider-runtime install apertis --data-dir C:\path\to\service-data
```

可替换为表中其他 ID。使用安装返回的 sdk_runtime_ref 配置已有 ProviderDefinition，并明确指定模型、端点和凭据引用。

Apertis 与 Nova 使用所选基址加 /chat/completions。Sarvam 的 base_url 是服务根，SDK 增加 /v1/chat/completions；本机代理带路径前缀时仍保留该前缀。旧自定义 OpenAI 端点不自动迁移为新接入。

## 客户端与权限

- **Apertis**：底层 SDK 没有公开 HTTP 客户端注入参数。在进行网络请求前关闭其默认客户端，接入受控 HTTP，并保留原生资源、请求构造和 SSE 解析。该私有字段适配只支持表中的集成包/SDK 版本，安装计划与运行时都检查；自定义锁不能绕过版本要求。
- **Amazon Nova**：使用 Nova API key 端点，仍复用原生 ChatAmazonNova。注入完整 OpenAI 根客户端；不读取 AWS 身份，不隐式切换为 Bedrock，不启用 nova_grounding/nova_code_interpreter 系统工具。具体模型及能力取用户配置，SDK 静态 Profile 不覆盖服务冻结声明。
- **Sarvam**：用 SDK 的环境对象固定根地址，通过公开 httpx_client 参数注入受控传输。每次请求由核心重新解析凭据并设置 api-subscription-key，移除 SDK 占位头及旧 Bearer 头；凭据轮换、撤销和目标授权继续沿用原机制。

SDK 内部重试均关闭。Sarvam 通过公开 request_options 设置超时和 max_retries=0，并用 additional_body_parameters 传递用户声明需要的 response_format；是否支持原生 JSON Schema 取决于实际模型/端点。LangChain 内部 ls_ 参数不进入 Sarvam API；不静默删除明确的模型参数。

## 消息、思考与工具

三种接入均保留 reasoning_effort，当前原生档位为 low/medium/high；未设置时沿用端点默认，非法档位明确报错。图片能力由模型和用户声明决定，目录静态标签不作硬限制。

Apertis 原始流类型会丢弃 reasoning/reasoning_content，并把工具增量误当成完整工具调用。兼容层通过 Pydantic 扩展已核验的原生类型，保留思考字段、工具 index 及可选的增量 ID/名称/参数，继续使用 SDK 的 SSE 解析；已验证两个并行工具的分片参数可正确组装。修改局限在当前 worker 的类型引用，退出时恢复。

Sarvam 用官方消息转换函数准备图片和完整文本，防止原生转换只取第一段助手文本。工具 ID、参数、结果和原始持久历史保持不变。三家均复用原生模型/工具绑定及 LangGraph/create_agent，不引入新 Agent 循环。

公开思考进入已有 reasoning 内容块。SDK 重复发送的固定模型名/消息 ID 等元数据只保留一次，避免字符串拼接成错误名称；这些已投影的固定身份字段出现矛盾时明确失败。

## 用量与错误

用量在流结束时统一结算：仅接受一组完整、一致的提供方计数，完全相同的重复记录只记一次。缺少计数或出现矛盾记录时，标准用量保持不可用，不补零、不把累计值重复相加；桥接消息保留有界的原始用量样本用于诊断。这些内部元数据不作为新增公共资源字段承诺。

此处理补齐 Sarvam 跳过无 choices 的末尾用量、Apertis 部分计数补零，以及 Nova 对缺失计数报错的问题。Sarvam 的流类型仅放宽 usage 的原始字典接收，其他消息结构仍由 SDK 校验；该类型适配同样要求表中的固定版本。

Apertis 原始错误处理会在未读流上访问 response.text，丢失实际状态。受控响应钩子改为使用 SDK 公共 APIError 保留 HTTP 状态并关闭响应，不把提供方错误正文或凭据写入公开错误。限流、取消和目标撤销已有实际 SDK 场景验证。

## API 与剩余验收

沿用 Provider 目录/CRUD、Turn/Run、Context、消息、模型发现 Job 和安装 CLI。无新增公共路径、字段、协议值或数据库迁移；OpenAPI 保持 **rc.52：151 操作 / 113 路径 / 302 Schema**。目录 ETag 和新类型的降级限制见[兼容性记录](../../reference/api/breaking-changes.md)。

模型发现仍走受控列表请求：Apertis/Nova 为基址加 /models，Sarvam 为根地址加 /v1/models 并使用专用认证头。本批只验证兼容列表的 Job 和缓存流程，未确认 Sarvam 官方提供完整模型列表接口；端点不支持时明确失败，不以 SDK 枚举或示例名称冒充官方在线目录，也不自动创建 ModelProfile。

运行和专项测试使用实际安装的 SDK 与模拟 HTTP。真实账号、官方全部模型能力、其他平台锁、Docker 和完整服务发布验收仍须继续；本批不开放语音、视频、Apertis 搜索/重排或 Nova 系统工具。

## 核验来源

通过 docs-langchain MCP 核对原生目录，并通过 reference-langchain MCP 检索原生类。reference-langchain MCP 核对 ChatAmazonNova、BaseChatModel 及 astream 参考入口；精确构造、解析和依赖以已发布 wheel 源码补充验证。

- [Apertis LangChain 集成](https://docs.apertis.ai/api/sdks/langchain/)、[集成包 0.2.0](https://pypi.org/project/langchain-apertis/0.2.0/)、[SDK 0.3.0](https://pypi.org/project/apertis/0.3.0/)。
- [LangChain Amazon Nova 集成](https://docs.langchain.com/oss/python/integrations/chat/amazon_nova)、[集成包 1.0.1](https://pypi.org/project/langchain-amazon-nova/1.0.1/)。
- [Sarvam LangChain 集成](https://docs.sarvam.ai/api/integration/langchain)、[集成包 0.1.2](https://pypi.org/project/langchain-sarvamcloud/0.1.2/)、[SDK 0.1.33](https://pypi.org/project/sarvamai/0.1.33/)。

- [ChatAmazonNova API 参考](https://reference.langchain.com/python/langchain-amazon-nova/chat_models/ChatAmazonNova)、[BaseChatModel.astream](https://reference.langchain.com/python/langchain-core/language_models/chat_models/BaseChatModel/astream)。
