---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 1Claw Shroud 网关接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [模型配置](../core-service/features/model-integration.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-14，I07m2d。1Claw 复用核心 ChatOpenAI/OpenAI 客户端，不安装额外 SDK。通过显式上游与 Agent 身份调用 Shroud 的 OpenAI Chat Completions 路线；本机 CoreService 的客户端访问方式保持原样。

## 配置

通过既有 Provider CRUD 设置：

```json
{
  "name": "shroud",
  "integration_id": "1claw",
  "protocol": "openai_chat",
  "base_url": "https://shroud.1claw.co/v1",
  "shroud": {
    "agent_id": "your-agent-id",
    "upstream_provider": "openai"
  },
  "credential_ref": "agent_api_key_credential_id",
  "model_profiles": [{
    "name": "your-model-id",
    "context_window_tokens": 16384,
    "max_output_tokens": 1024,
    "vision": true,
    "tool_calling": true,
    "structured_output": true,
    "reasoning": true,
    "reasoning_effort": "high"
  }]
}
```

示例是 ProviderDefinition，外层 write_scope/enabled 等字段见 [POST Provider](../../../reference/api/operations.md#createprovider)。模型及能力必须符合真实上游；字段不是模型能力保证。

credential_ref 指向 **1Claw Agent API Key**，不是上游模型厂商的 key。用户须事先在 Shroud 配好上游凭据或相应计费方式；本服务不创建 Vault、不调整计费、不启用付费套餐，也不提供管理这些资源的 API。

agent_id 与 upstream_provider 必填，仅允许受限的 ASCII 标识符，拒绝冒号分隔符注入、换行或控制字符。此配置对象只允许用于 integration_id=1claw，且不得设置非空 sdk_runtime_ref；现阶段只支持 openai_chat，不自动把其他响应格式转换成 Chat Completions。

## 请求和权限

每次派发前按固定端点、实时权限和凭据状态检查，注入 `X-Shroud-Provider` 与 `X-Shroud-Agent-Key: agent_id:agent_api_key`。不会把该 key 作为 OpenAI Bearer token，也不会继承 SDK 请求中的未批准上游 key、上游覆盖或模型覆盖头。专用头语义见 [1Claw 官方 MCP 仓库说明](https://github.com/1clawai/1claw-mcp) 与 [官方 SDK 示例](https://www.npmjs.com/package/%401claw/sdk)；网关上游和凭据前置条件见 [Shroud 官方说明](https://1claw.dev/shroud)。LangChain 目录的 ChatOpenAI 兼容接入方式已通过 docs-langchain MCP 核对。

shroud 配置参与项目激活摘要及冻结目标检查：外部修改 Agent ID 或上游后必须重新激活，旧 Run/Job 仍不能使用改变后的路由；凭据值按同一引用实时解析，支持轮换和撤销。

图片、reasoning_effort、工具、结构化输出、用量与原生重试沿用已实现的 ChatOpenAI 路线；不推测上游未公开的思考内容。Provider 连接测试、实际 Run 和 Context 读回使用同一模型工厂。模型发现使用受控 `/models` 和相同专用认证头，是否提供列表由真实网关决定；独立 embedding_profile 保持原端点和凭据语义。

## 契约和验证

API rc.54 新增 ShroudOptions 和 ProviderDefinition 可选 shroud 字段，151 操作/113 路径不变，304 Schema。旧 Provider 省略/null 时仍不输出新字段，也不改变旧激活摘要；新功能的严格客户端需要更新类型，见[兼容性记录](../../reference/api/breaking-changes.md)。

13 个新增专项和 52 个已有目录/模型/Azure/API 场景，共 65 个不同场景通过。验证包含真实原生客户端的专用认证、轮换、图片/强度、覆盖头清除、列表读取、配置拒绝、两种目标变化与持久 HTTP Run/Context。新入口见 [Shroud 测试](../../../../CoreService/tests/api/test_shroud_provider.py)。真实 1Claw 账号和网关实际计费/模型能力尚未验收，不把模拟端点结果当成在线验证。
