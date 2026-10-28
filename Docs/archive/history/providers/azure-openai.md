---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Azure OpenAI 原生部署接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回文档索引](../../legacy-documentation-home.md) · [当前能力](../../overview/current-capabilities.md#providers) · [任务清单](../core-service/implementation.md)

2026-09-14，I07m2c：接通目录中的 `AzureChatOpenAI`，复用核心已有的 `langchain-openai 1.6.0` 与 `openai 3.8.0`。不安装独立 SDK 环境，不增加依赖或模型权重下载。当前目录为 49 available / 34 pending，其中 12 项使用核心客户端、37 项使用独立 SDK worker，共 52 种条目/协议组合。

## 接入范围

此条目使用 Azure 传统带日期版本的 Chat Completions API，`integration_id=azurechatopenai`、`protocol=openai_chat`。核心构造受控的 `AzureOpenAI/AsyncAzureOpenAI`，把客户端资源交给 LangChain 的 `AzureChatOpenAI`；工具调用、图片转换、流式消息和结构化输出复用原生实现，可直接用于 LangGraph 的 `create_agent`。

Microsoft 的新版 Azure v1 API 使用 `/openai/v1/` 与 `ChatOpenAI`，通常不需要日期版本；它与本条目是两种明确选择。已有自定义 OpenAI 兼容配置保持原路由，本次不自动迁移，也不把新版 v1 路由包装成传统部署路由。[LangChain Microsoft 集成](https://docs.langchain.com/oss/python/integrations/providers/microsoft)、[AzureChatOpenAI 参考](https://reference.langchain.com/python/langchain-openai/chat_models/azure/AzureChatOpenAI)。

## 配置和 API

通过既有 [POST /providers](../../../reference/api/operations.md#createprovider) 创建，修改使用 [PATCH /providers/{provider_id}](../../../reference/api/operations.md#patchprovider)。示例部署必须实际存在，能力声明与强度档位须按该部署对应的模型填写：

```json
{
  "write_scope": {"scope": "user"},
  "enabled": true,
  "definition": {
    "name": "azure",
    "integration_id": "azurechatopenai",
    "protocol": "openai_chat",
    "base_url": "https://your-resource.openai.azure.com",
    "azure_openai": {"api_version": "2025-04-01-preview"},
    "credential_ref": "credential_id_from_creation",
    "model_profiles": [{
      "name": "my-deployment",
      "context_window_tokens": 16384,
      "max_output_tokens": 1024,
      "vision": true,
      "tool_calling": true,
      "structured_output": true,
      "reasoning": true,
      "reasoning_effort": "high"
    }]
  }
}
```

| 字段 | 语义 |
|---|---|
| `base_url` | Azure 资源根地址；也可为用户明确配置的反向代理前缀。不要填写 `/openai/v1` 或完整部署/完成路径 |
| `azure_openai.api_version` | 必填的日期版本，支持 `YYYY-MM-DD`、`YYYY-MM-DD-preview`，日期须有效；不猜最新版本、不自动回退。格式有效不代表 Azure 实际支持该版本 |
| `model_profiles[].name` | **部署名**，也是模型引用 `azure/my-deployment` 的后半段；不自动替换成底层基础模型名。须为单个字面路径段，拒绝目录跳转、分隔符、转义百分号、空白、控制字符或查询/片段字符 |
| `credential_ref` | 既有系统钥匙环/环境引用凭据的 ID；值每次 HTTP 派发前重新解析，经 `api-key` 请求头发送 |
| `sdk_runtime_ref` | 本条目不得设置非空值，使用核心已有依赖 |
| `vision/reasoning/tool_calling/structured_output` | 以实际模型与用户配置为准；不使用目录表中的静态多模态标签作为硬限制 |

示例采用支持推理模型的日期版本；`reasoning_effort` 的引入和模型/API 版本范围见 [Microsoft 版本记录](https://learn.microsoft.com/azure/foundry/openai/api-version-lifecycle#api-version-changelog)。部署可用版本仍应在实际资源上确认。

实际请求为 `POST {base_url}/openai/deployments/{deployment}/chat/completions?api-version={api_version}`。`reasoning_effort` 和输出上限通过原生客户端传递；服务不推测模型未公开返回的思考内容。某部署/API 版本不支持参数时，保留真实失败诊断，不静默删除参数或换部署。API-key 请求头和版本查询语义由 [Microsoft REST 参考](https://learn.microsoft.com/azure/foundry/openai/reference#authentication) 支持；异步部署客户端见 [Microsoft 迁移示例](https://learn.microsoft.com/azure/foundry-classic/openai/how-to/migration#async)。本阶段通过 docs-langchain、reference-langchain 和 Microsoft Learn MCP 核对文档，并核对已安装版本源码。

既有 [Provider 连接测试](../../../reference/api/operations.md#testprovider) 与 [创建对话轮次](../../../reference/api/operations.md#createturn) 使用同一工厂；Run、SSE、用量、Context 和恢复接口沿用既有契约。独立 `embedding_profile` 保持其自身 OpenAI 端点、模型和凭据语义，不套用 Azure 聊天部署的路径或认证头。

## 认证、冻结和发现边界

- 此阶段仅实现 API Key。环境引用必须由 Credential API 显式登记；SDK 不借用进程中的 Azure AD token、API key、端点、组织或默认版本。API Key 与 AD token 的互斥按照固定 SDK 实际行为处理。
- 派发前校验资源地址、部署完成路径和唯一 `api-version` 查询项，然后重新授权并解析凭据。禁止重定向、同步传输及 SDK 隐藏重试；取消关闭受控请求。
- `azure_openai` 参与项目激活摘要与冻结目标核验。外部修改项目 API 版本后须重新激活；激活新版本也不会使旧 Run/Job 的冻结绑定自动获得新目标权限。
- [GET /providers/{provider_id}/models](../../../reference/api/operations.md#listprovidermodels) 返回已声明的部署。`POST .../models/discover` 对本条目返回 422 `model_capability_unsupported`；Azure 管理端部署发现尚未接入，不调用通用 `/models` 冒充部署列表。
- Entra ID、托管身份、管理端部署发现、其他 Azure AI 集成类型仍未实现。没有真实 Azure 账号验收记录，本阶段不宣称已验证在线部署的所有模型或参数。

## 契约和验证

设计规范升级至 rc.53：新增 `AzureOpenAIOptions` 和 ProviderDefinition 可选字段 `azure_openai`，共 303 Schema；151 个操作、113 条路径和协议枚举不变。字段仅对新 Azure 条目必填，其他条目不得填写非空对象，旧 Provider 省略该字段的序列化/激活摘要保持原样。使用新字段的严格客户端须升级类型；配置导出及旧服务回滚限制见[兼容性记录](../../reference/api/breaking-changes.md)。

验证入口：[原生 Azure 适配](../../../../CoreService/tests/integrations/test_azure_models.py)、[HTTP 配置与运行](../../../../CoreService/tests/api/test_azure_providers.py)、[目录与旧配置兼容](../../../../CoreService/tests/api/test_provider_integrations.py)、[API 盘点](../../../../CoreService/tests/compatibility/test_api_inventory.py)。阶段验证结果见[实施记录](../core-service/implementation.md)。真实账号、其他平台和全目录终验继续保留在任务清单中。
