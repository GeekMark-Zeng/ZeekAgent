---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Cloudflare Workers AI 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-15，I07m2e。使用 ChatCloudflareWorkersAI 原生 REST 客户端，明确选择 openai_compatible 路线；不是 Workers 内的 env.AI binding。V1 本接入不启用 AI Gateway、原始 ai/run 或远端资源管理。

## 配置与安装

```powershell
zeekagent provider-runtime install chatcloudflareworkersai --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

没有代理时省略最后两个参数。42 包 Windows x64 / Python 3.12 完整锁已实际安装；固定 langchain-cloudflare 0.3.9、langchain-core 1.6.3、langchain-openai 1.6.2。依赖继续在安装时下载到独立环境，核心依赖未增加。

ProviderDefinition 使用 integration_id=chatcloudflareworkersai、protocol=openai_chat，必须填写已安装 sdk_runtime_ref 和 cloudflare.account_id。账号为 32 位小写十六进制 ID，凭据引用表示 API token；账号 ID 与密钥不是同一字段。base_url 为明确 API 根，示例 https://api.cloudflare.com/client/v4；不要再拼接账号路径。实际聊天路径为 /accounts/{account_id}/ai/v1/chat/completions，模型名保留在请求体。

cloudflare.account_id 参与项目激活摘要和运行的冻结目标。账号改变后重新激活；新配置获激活后，旧运行也不能借新授权改用另一个账号。每次派发重新解析 token，SDK 认证头被覆盖，其他账号/路径/查询参数拒绝；未启用的 Gateway 和会话归属头移除。独立 embedding 沿用原配置，不把聊天账号强加到独立 embedding 端点。

## 原生行为与能力

通过 docs-langchain/reference-langchain MCP 核对 BaseChatModel 和 Chat 兼容入口；参考服务未提供此专有符号，补充检查固定发行包、[官方集成源码](https://github.com/cloudflare/langchain-cloudflare)及[Cloudflare 官方接口](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/)。

复用原生路径、请求、异步 HTTP 和流解码；对其 OpenAI 兼容流投影补齐工具分片、公开 reasoning 和完整实际 usage。标准消息/工具转换复用 LangChain。旧原生按模型名称移除 max_tokens、转换 Schema 或嵌入工具 JSON 的规则不覆盖用户的明确模型声明：保留 max_tokens、reasoning_effort、图片、完整工具历史和原始 JSON Schema，由实际端点确认支持。

针对上游特殊处理的 GPT-OSS 与 Mistral 名称，已验证输出上限与 Schema 实际发送且不改名。未设置强度时不发送 reasoning_effort；不把目录上的多模态标记作为图片输入限制。实际模型可能拒绝其不支持的组合，服务不会默默丢掉字段。完整一致用量才记为实际 token；缺失、部分、布尔、小数或冲突记录保持未知，不猜累计值与增量值。原始公开用量记录保留。

## 阶段验证

29 项原生/HTTP/通用参数场景、17 项账号配置/授权/特殊模型规则场景及 54 项旧 Provider/目录/API 回归，共 100 个不同场景通过。聊天查询参数保护先复现失败再修复，定向复验通过；Ruff/mypy 通过，未运行全服务测试套件。见[账号与契约测试](../../../../CoreService/tests/api/test_cloudflare_provider.py)、[原生矩阵](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[参数流与用量](../../../../CoreService/tests/integrations/test_synchronous_sdk_models.py)。

真实 SDK 使用受控模拟 HTTP；真实 Cloudflare 账号及其他平台仍待验收。I07m2e 时模型发现暂不支持；后续 I07h2 已接入官方账号级列表和分页，当前边界见[模型发现](../core-service/features/cloudflare-discovery.md)。

API rc.56 新增 CloudflareOptions 和 ProviderDefinition.cloudflare；151 操作/113 路径不变，305 Schema。旧配置省略/null 保持原序列化；严格客户端使用新类型需升级，见[兼容性记录](../../reference/api/breaking-changes.md)。目录 60 available / 23 pending、47 SDK、63 条目/协议组合，修订 2026-09-15.6。正式发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备）。
