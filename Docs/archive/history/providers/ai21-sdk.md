---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# AI21 Studio 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [同步传输](synchronous-sdk.md)

2026-09-15，I07m3r。ChatAI21 已通过原生 AI21 Studio SDK 接通，使用 openai_chat 和明确服务根（示例 https://api.ai21.com/studio/v1）；用户必须安装 SDK 并填写 sdk_runtime_ref、具体模型和凭据。复用 LangChain 原生执行器与 AI21 HTTP/SSE，模型请求仍由核心逐次授权和注入凭据；不启用 AI21 的 Bedrock、Vertex、Azure 或 Maestro 客户端。

```powershell
zeekagent provider-runtime install chatai21 --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

Windows x64 / Python 3.12 完整锁 49 包已实际安装：langchain-ai21 1.2.0、ai21 3.3.0、langchain-core 0.3.86、langchain-openai 0.2.14、openai 1.109.1。旧依赖只进入独立环境，核心不降级；包包含 tokenizer 依赖，但聊天工厂不初始化本地分词器或下载权重。

官方框架模式通过 docs-langchain/reference-langchain MCP 核对；ChatAI21 专有符号当前参考服务未返回结果，因此同时检查固定发行包源码和官方资料：[集成发行包](https://pypi.org/project/langchain-ai21/1.2.0/)、[请求](https://docs.ai21.com/reference/jamba-1-6-api-ref)、[响应](https://docs.ai21.com/reference/jamba-api-response)、[工具调用](https://docs.ai21.com/docs/function-calling)。

固定集成会把消息列表转成字符串、按模型名包含 jamba 选择工厂，并漏掉流工具分片；服务以 LangChain 官方消息转换保留图片和完整工具历史，再交给原生 AI21 请求类型/客户端。明确使用 Studio Chat 路线后不依赖模型名称子串，也不改写模型名。流转换复用已锁定 LangChain OpenAI 的标准分片转换，保留公开 reasoning 和工具 index/id；私有转换钩子有依赖版本门槛。

max_tokens 和 stop 实际发送；reasoning_effort 仅在显式配置时发送。图片、强度、JSON Schema 等能力以用户声明及端点实际支持为准，当前验证证明参数被完整传递，不宣称全部官方 Jamba 模型都支持图片、思考档位或严格 Schema。官方文档中的 JSON mode 不等同于严格 Schema；若具体模型仅支持 JSON mode，应将 structured_output 声明为 false 并使用已有工具式结构化流程。服务不会静默降低声明或悄悄丢弃参数。

沿用 SDK 本身的流用量，不额外塞入 OpenAI 特有 stream_options。SDK 尝试数设为 1，避免 0 被原生构造器替换；HTTP 错误测试证明单次派发。完整、非负整数且合计一致的实际 usage 才结算，缺失/部分/布尔/小数或冲突记录保持未知，重复相同用量只计一次。模型发现沿用受控 /models；端点未提供时明确失败，可手动配置，不以 SDK 静态模型名伪造在线列表。

15 项原生/HTTP 公共场景、9 项同步模型专项、2 项版本校验及 20 项目录回归，共 46 个不同场景通过；新增流工具、嵌套 Schema、图片结构/工具历史和停止词、非传统模型名、六类用量和身份变化已验证。测试见[公共矩阵](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[同步专项](../../../../CoreService/tests/integrations/test_synchronous_sdk_models.py)与[HTTP 对话](../../../../CoreService/tests/api/test_common_sdk_providers.py)。真实 SDK 使用模拟 HTTP，实际 AI21 账号及其他 OS 未验收；未运行全服务套件。

API rc.55、151 操作/113 路径/304 Schema 不变；目录为 58 available / 25 pending、45 SDK、61 条目/协议组合，修订 2026-09-15.4。缓存和降级见[兼容性记录](../../reference/api/breaking-changes.md)。正式发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备）。
