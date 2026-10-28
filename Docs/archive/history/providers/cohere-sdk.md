---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Cohere V2 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md#providers)

2026-09-15，I07m3p。ChatCohere 已通过独立原生 SDK 接入，使用新增的 cohere_chat 协议。聊天走服务根下的 POST /v2/chat，模型发现走 GET /v1/models；示例根地址为 https://api.cohere.com。必须显式配置 integration_id=chatcohere、sdk_runtime_ref、base_url、凭据和实际模型；目录建议不自动覆盖配置。

```powershell
zeekagent provider-runtime install chatcohere --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

不需要代理时省略最后两个参数。完整 Windows x64 / Python 3.12 哈希锁共 46 包，固定 langchain-cohere 0.6.0、cohere 5.21.1、langchain-core 1.6.3，已实际安装。核心 wheel 只增加桥接与锁文件，依赖在安装阶段下载到独立环境。

原生类和接口通过 docs-langchain/reference-langchain MCP 核对：[ChatCohere 参考](https://reference.langchain.com/python/langchain-cohere/langchain_cohere/chat_models/ChatCohere)。具体行为另核对固定发行包源码与 [Cohere 流协议](https://docs.cohere.com/reference/chat-stream)、[工具流事件](https://docs.cohere.com/v2/docs/tool-use-streaming)、[思考配置](https://docs.cohere.com/docs/reasoning)。不引入 Deep Agents。

## 调用与模型能力

复用 ChatCohere、LangChain 消息/工具转换和 Cohere 原生 Client/AsyncClient、V2 请求类型及 SSE 解析。公开 HTTP 客户端注入接口接入核心受控传输；每次请求重新验证目标、授权和凭据，SDK 持有非秘密占位值，不自行寻找环境中的密钥或重试。取消及流关闭沿用既有生命周期。独立环境不等于操作系统沙箱。

文本、标准图片、完整工具 Schema、结构化输出与公开思考已验证；图片资格由具体模型及用户 vision 声明决定。结构化结果使用 Cohere 原生 response_format.type=json_object 和 schema 字段，实际模型必须支持。适配器不按目录中静态的多模态标记拒绝图片，也不保证所有 Cohere 模型接受同一能力组合。

reasoning_effort 的映射如下；用户仍需声明 reasoning=true，非空 reasoning_effort_levels 用于校验模型档位。

| 配置 | 发往 Cohere 的参数 |
|---|---|
| 省略或 null | 不发送 thinking，保留具体模型默认行为 |
| none | thinking.type=disabled |
| enabled | thinking.type=enabled |
| 其他值，例如 low/medium/high | HTTP 派发前明确拒绝，不猜测档位对应的 token 数 |

当前没有公开数值 thinking.token_budget 配置。公开返回的 thinking 和 tool_plan 转为标准 reasoning 内容；历史工具消息只使用实际保存的计划，不插入 SDK 的示例兜底句。tool_plan 同时按原生字段保留以供工具续轮；引用事件保留在公开响应元数据中。

## 工具、用量与发现

固定集成版本的工具转换会扁平化嵌套参数，并不接受本服务标准工具字典。因此通过 LangChain 的官方工具转换函数生成完整 Schema，再构造原生 ToolV2/ToolV2Function，保留嵌套约束、nullable、默认值和 required。auto 使用默认选择，required/any 映射 REQUIRED，none 映射 NONE；不支持强制指定某个工具。

原生 V2 事件投影为 LangChain 工具分片，按真实 index/id 关联并行调用，参数尚未结束时即可向调用者输出。缺失终止事件、未结束工具、无起始事件的参数、重复终止以及供应商报告失败都明确失败，不能发布为成功回答。

实际用量只读取 usage.tokens；billed_units 是另一个计费口径，原样保留在 raw_usage，不能替代实际输入/输出 token。完整的非负整数计数才进入标准 usage；缺失、部分或小数值保持未知，不补零或估算。浮点表示的整数可以无损转换。

模型列表调用原生分页接口，限定 endpoint=chat，处理 next_page_token 并拒绝重复游标。只投影模型名称，未知能力继续未知；列表返回的 context_length 不冒充最大输入 token，也不自动覆盖用户窗口设置。发现入口只允许所需只读模型路径，不允许借发现权限发起聊天。

## 验证与契约

40 个不同新增场景与 65 个已有协议/Provider/API 场景，共 105 项分批通过。包括实际隔离 SDK 进程、HTTP 对话与模型发现 Job、图片/工具/Schema、强度、公开思考、嵌套 Schema、交错参数流、工具计划历史、引用、用量、分页及错误/取消/撤销。新增测试首先暴露并修复原生工具转换不兼容；此前失败只定向复跑，没有运行完整服务测试套件。

测试入口：[公共原生矩阵](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[Cohere 配置与发现](../../../../CoreService/tests/integrations/test_cohere_sdk.py)、[流事件](../../../../CoreService/tests/integrations/test_cohere_stream.py)、[HTTP 服务](../../../../CoreService/tests/api/test_common_sdk_providers.py)。实际 SDK 使用受控模拟 HTTP 端点，真实 Cohere 账号和其他操作系统尚未验收。

API 升至 1.0.0-rc.55，151 操作/113 路径/304 Schema 不变；ProviderProtocol 新增 cohere_chat。严格枚举客户端即使只读取接入目录，也须更新类型，迁移与回滚说明见[兼容性记录](../../reference/api/breaking-changes.md)。不新增数据库迁移。当前目录 57 available / 26 pending、44 SDK、13 项核心客户端、60 条目/协议组合，修订 2026-09-15.3。

三阶段合并后正式发布剩余暂估 11%–20%、6–11 开发人日（环境齐备），主要为其余专用 SDK/云认证、完整联合回归和真实服务/平台终验；尚未达到剩余 10% 以内。
