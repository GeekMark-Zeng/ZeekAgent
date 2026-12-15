---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 独立 SDK 环境与模型调用

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


当前源码例外：显式 SDK 锁 1.1 支持带完整构建工具锁的源码包；1.0 默认仍仅 wheel。来源哈希、构建环境和兼容性见[源码构建](../core-service/features/source-builds.md)。

[返回索引](../../legacy-documentation-home.md) · [模型配置](../core-service/features/model-integration.md) · [API 兼容性记录](../../reference/api/breaking-changes.md)

## 当前交付范围

I07m3a 接入 ChatDeepSeek，I07m3c 增加 Gemini Developer API、Ollama、Groq、OpenRouter、Qwen/QwQ 和 Moonshot。原生 SDK、流式消息和工具绑定在独立 Python 环境中运行；原有三协议客户端继续可用。I07m3d 继续加入 Fireworks、Together、xAI 和 Perplexity，后者支持显式 Chat/Responses 选择。当前目录共 83 项，其中 13 项使用原受控客户端，70 项使用 worker，其余 0 项为 pending；I07m3e 新增 Cerebras、Nebius、SambaNova 和 Upstage，见[新增适配](additional-sdk-adapters.md)；此前四种见[原接入说明](partner-sdk-adapters.md)。I07m3f 新增 MistralAI、Baseten 和 ClovaX，见[接入说明](mistral-baseten-clova.md)。I07m3g 接入 NVIDIA 标准 NIM Chat，构造/传输与版本约束见[NVIDIA 说明](nvidia-sdk.md)。I07m3h 新增 AIMLAPI、Crusoe、Featherless AI、Doubleword 与首批 LangChain 0.3 兼容，见[接入说明](legacy-sdk-adapters.md)。I07m3i 新增十种社区接入及完整依赖锁，见[此前矩阵](expanded-community-sdk.md)。I07m3j 新增 Apertis、Amazon Nova 和 Sarvam，构造/认证/版本/消息边界见[本批说明](native-client-sdk.md)。

I07m2c 接通 AzureChatOpenAI，直接复用核心已有 langchain-openai/openai；API Key 模式无需 provider-runtime install，ProviderDefinition.sdk_runtime_ref 不得设置；cloud_identity 模式须安装 Azure 身份 SDK，并填写 cloud_identity.sdk_runtime_ref，见[云身份](cloud-identity.md)。部署路由、API 版本与 API Key 边界见[Azure 接入](azure-openai.md)。

```mermaid
flowchart LR
    A[LangGraph / create_agent] --> B[核心服务 SDKChatModel]
    B <-->|有界消息与公开结果| C[独立环境原生模型 SDK]
    C -->|请求 HTTP| D[核心服务受控 HTTP]
    D -->|实时授权与凭据| E[用户配置的 Provider]
    E --> D
    D -->|原生响应流| C
```

不把独立依赖环境称为操作系统沙箱。SDK 是用户明确安装并信任的代码；本实现为已接入的原生 HTTP 客户端提供受控传输，不宣称能约束任意恶意第三方 Python 代码。需要其他 SDK 的特殊构造、签名或非 HTTP 传输时，必须分别实现和验证，不能仅替换包名就标为可用。

缺少本平台内置锁时，可显式运行 `provider-runtime resolve <integration_id> --output <new-plan.json>`，在实际目标机器重新生成完整哈希计划，再审核并安装。已实现流程与实机验收边界见[目标机器解析](sdk-resolution.md)。

## 安装

当前随 wheel 提供 69 种接入的 Windows x64 / Python 3.12 完整哈希锁，以及 Apple 本机接入的 macOS arm64 / Python 3.12 锁。核心 wheel 只包含小型锁文件和桥接代码；执行安装命令时才下载 SDK 及依赖。下面命令中的 chatdeepseek 可换为下表任一 integration_id。

```powershell
zeekagent provider-runtime validate chatdeepseek
zeekagent provider-runtime install chatdeepseek --data-dir C:\path\to\service-data
```

validate 校验计划结构并输出 sdk_runtime_ref，不安装、不表示环境已就绪。install 使用相同服务数据目录，输出可写入 ProviderDefinition 的引用。DeepSeek 的 Windows 内置锁固定 langchain-deepseek 1.1.0，完整依赖含 langchain-core 1.6.3、langchain-openai 1.6.2 和 openai 3.13.0；这些版本与核心进程的依赖隔离。

需要安装代理时，显式选择环境变量，不把代理值写入计划或参数列表：

```powershell
zeekagent provider-runtime install chatdeepseek --data-dir C:\path\to\service-data --proxy-env ALL_PROXY --timeout-seconds 900 --verbose
```

--proxy-env 仅影响安装进程，不改变模型连接策略。--verbose 将安装输出写到 stderr，stdout 仍输出 JSON。默认安装期限 600 秒，可覆盖；导入验证另有 30 秒上限。

也可将第一个位置参数换成审核过的 JSON 锁文件路径。计划包含 schema_version、integration_id、system、machine、requirements；requirements 使用现有完整 wheel 哈希结构，每个包必须给出名称、精确版本和 SHA-256。1.0 计划只允许 wheel；1.1 仅允许显式 source_builds 及完整构建工具锁中的源码构建，缺失哈希或不匹配时失败，不自动补装构建依赖。只接受已实现的 70 种 SDK 接入，不允许任意导入类；其他平台可在目标机器显式 resolve 生成对应锁；Apple 锁已核对，但 macOS/Linux 原生执行尚需实机验收。

| integration_id | 固定原生集成包 | 锁内 wheel 数 | protocol | base_url 示例 |
|---|---|---|---|---|
| chatdeepseek | langchain-deepseek 1.1.0 | 39 | openai_chat | https://api.deepseek.com |
| chatgroq | langchain-groq 1.1.3 | 35 | openai_chat | https://api.groq.com |
| chatopenrouter | langchain-openrouter 0.2.8 | 36 | openai_chat | https://openrouter.ai/api/v1 |
| chatqwen | langchain-qwq 0.3.5 / ChatQwen | 47 | openai_chat | https://dashscope-intl.aliyuncs.com/compatible-mode/v1 |
| chatqwq | langchain-qwq 0.3.5 / ChatQwQ | 47 | openai_chat | https://dashscope-intl.aliyuncs.com/compatible-mode/v1 |
| chatmoonshot | langchain-moonshot 0.1.0 | 39 | openai_chat | https://api.moonshot.ai/v1 |
| chatgooglegenerativeai | langchain-google-genai 4.4.0 | 42 | google_genai | https://generativelanguage.googleapis.com |
| chatollama | langchain-ollama 1.1.0 | 35 | ollama_chat | http://127.0.0.1:11434 |
| chatfireworks | langchain-fireworks 1.6.1 | 46 | openai_chat | https://api.fireworks.ai/inference |
| chattogether | langchain-together 0.4.0 | 47 | openai_chat | https://api.together.xyz/v1 |
| chatxai | langchain-xai 1.3.0 | 47 | openai_chat | https://api.x.ai/v1 |
| chatperplexity | langchain-perplexity 1.4.1 | 35 | openai_chat / openai_responses | https://api.perplexity.ai |
| chatcerebras | langchain-cerebras 0.8.2 | 39 | openai_chat | https://api.cerebras.ai/v1 |
| chatnebius | langchain-nebius 0.1.3 | 39 | openai_chat | https://api.studio.nebius.ai/v1 |
| chatsambanova | langchain-sambanova 1.1.1 | 36 | openai_chat | https://api.sambanova.ai/v1 |
| chatupstage | langchain-upstage 0.7.7 | 46 | openai_chat | https://api.upstage.ai/v1/solar |
| chatmistralai | langchain-mistralai 1.1.6 | 43 | openai_chat | https://api.mistral.ai/v1 |
| chatbaseten | langchain-baseten 0.2.4 | 40 | openai_chat | https://inference.baseten.co/v1 |
| chatclovax | langchain-naver 0.1.1 | 40 | openai_chat | https://clovastudio.stream.ntruss.com/v1/openai |
| chatnvidia | langchain-nvidia-ai-endpoints 1.4.3 | 42 | openai_chat | https://integrate.api.nvidia.com/v1 |
| chataimlapi | langchain-aimlapi 0.1.3 | 48 | openai_chat | https://api.aimlapi.com/v1 |
| chatcrusoe | langchain-crusoe 0.2.2 | 41 | openai_chat | https://api.inference.crusoecloud.com/v1 |
| chatfeatherlessai | langchain-featherless-ai 0.1.2 | 40 | openai_chat | https://api.featherless.ai/v1 |
| chatdoubleword | langchain-doubleword 0.2.1 | 44 | openai_chat | https://api.doubleword.ai/v1 |
| chathubris | langchain-hubris 0.1.1 | 39 | openai_chat | https://api.hubris.pw/v1 |
| chatopenzoo | langchain-openzoo 0.1.0 | 39 | openai_chat | https://api.openzoo.fun/v1 |
| chatbrainiall | langchain-brainiall 0.1.2 | 39 | openai_chat | https://api.brainiall.com/v1 |
| chatduel | langchain-duel 0.1.0 | 40 | openai_chat | https://duelagents.com/v1 |
| chatnetmind | langchain-netmind 0.1.0 | 122 | openai_chat | https://api.netmind.ai/inference-api/openai/v1 |
| chatneuralwatt | langchain-neuralwatt 0.1.0 | 39 | openai_chat | https://api.neuralwatt.com/v1 |
| chatthalam | langchain-thalam 0.1.0 | 39 | openai_chat | https://api.thalam.ai/v1 |
| chatgreennode | langchain-greennode 0.0.1 | 69 | openai_chat | https://maas.api.greennode.ai/v1 |
| chatempiriolabs | langchain-empiriolabs 0.1.0 | 39 | openai_chat | https://api.empiriolabs.ai/v1 |
| chattelnyx | langchain-telnyx 1.0.0 | 41 | openai_chat | https://api.telnyx.com/v2/ai/openai |
| apertis | langchain-apertis 0.2.0 | 35 | openai_chat | https://api.apertis.ai/v1 |
| chatamazonnova | langchain-amazon-nova 1.0.1 | 38 | openai_chat | https://api.nova.amazon.com/v1 |
| chatsarvam | langchain-sarvamcloud 0.1.2 | 35 | openai_chat | https://api.sarvam.ai |
| modelscopechatendpoint | langchain-modelscope-integration 0.1.1 | 68 | openai_chat | https://api-inference.modelscope.cn/v1 |
| chatinterfaze | interfaze-langchain 1.0.0 | 42 | openai_chat | https://api.interfaze.ai/v1 |
| chatwriter | langchain-writer 0.3.5 / writer-sdk 2.3.0 | 36 | openai_chat | https://api.writer.com |
| chatyutorinavigator | langchain-yutori 0.2.0 | 49 | openai_chat | https://api.yutori.com/v1 |
| chathuggingface | langchain-huggingface 1.2.2 / huggingface-hub 1.31.0 | 42 | openai_chat | https://router.huggingface.co/v1 |
| chatlitellm | langchain-litellm 0.7.1 / litellm 1.100.1 | 75 | openai_chat | 用户明确配置兼容端点 |
| chatcohere | langchain-cohere 0.6.0 / cohere 5.21.1 | 46 | cohere_chat | https://api.cohere.com |
| chatai21 | langchain-ai21 1.2.0 / ai21 3.3.0 | 49 | openai_chat | https://api.ai21.com/studio/v1 |
| chatpipeshift | langchain-pipeshift 0.1.1 / openai 1.109.1 | 63 | openai_chat | https://api.pipeshift.com/api/v0 |
| chatcloudflareworkersai | langchain-cloudflare 0.3.9 / langchain-openai 1.6.2 | 42 | openai_chat | https://api.cloudflare.com/client/v4 |
| chatgradient | langchain-gradient 1.0.0 / pydo 0.39.0 | 55 | openai_chat | https://inference.do-ai.run |
| chatalephantai | langchain-alephantai 0.1.1 / alephantai 0.1.0 | 42 | openai_chat | https://ai.alephant.io/v1 |
| chatkserve | langchain-kserve 0.2.3 / langchain-openai 1.6.2 | 39 | openai_chat | 显式 KServe 服务根 |
| chatparallel | langchain-parallel 0.5.0 / langchain-openai 1.0.0 | 42 | openai_chat | https://api.parallel.ai |
| chatpredictionguard | langchain-predictionguard 0.3.0 / predictionguard 2.11.2 | 42 | openai_chat | https://api.predictionguard.com |
| chatxinference | langchain-xinference 0.1.2 / xinference-client 1.16.0 | 49 | openai_chat | http://127.0.0.1:9997 |
| chatdiffbot | langchain-diffbot 0.1.1 / diffbot-python 0.2.3 | 45 | openai_chat | https://llm.diffbot.com/rag/v1 |
| chatseekrflow | langchain-seekrflow 0.1.0 / seekrai 0.4.4 | 61 | openai_chat | https://flow.seekr.com/v1 |
| azureaichatcompletionsmodel | langchain-azure-ai 1.2.10 / AzureAIOpenAIApiChatModel | 72 | openai_chat | https://resource.services.ai.azure.com/openai/v1 |
| chatdatabricks | databricks-langchain 0.20.0 / langchain-openai 1.6.2 | 155 | openai_chat | https://workspace.cloud.databricks.com/serving-endpoints |
| chatabso | langchain-abso 0.1.3 / langchain-openai 0.2.14 | 40 | openai_chat | 用户明确给出网关根 |
| chatcontextual | langchain-contextual 0.4.5 / contextual-client 0.4.0 | 41 | contextual_generate | https://api.contextual.ai/v1 |
| chatrunpod | langchain-runpod 0.2.0 / langchain-openai 0.2.14 | 41 | runpod_jobs | https://api.runpod.ai/v2 |
| chatkinetica | langchain-kinetica 1.3.0 / gpudb 7.2.3.12 | 52 | kinetica_sql | 用户明确给出数据库 JSON API 根 |
| chatvertexai | langchain-google-vertexai 3.2.4 / google-cloud-aiplatform 1.165.1 | 72 | google_vertex | 用户明确给出 Vertex API 根 |
| chatanthropicvertex | langchain-google-vertexai 3.2.4 / anthropic 0.125.0 | 72 | anthropic_vertex | 用户明确给出 Vertex API 根 |
| chatbedrock | langchain-aws 1.7.6 / boto3、botocore 1.43.94 | 46 | bedrock_converse | 用户明确给出 Bedrock Runtime 根 |
| chatwatsonx | langchain-ibm 1.1.0 / ibm-watsonx-ai 1.7.2 | 54 + 2 构建工具 | watsonx_chat | 用户明确给出 Watsonx 根、API 版本和项目/空间 |
| chatocigenerativeai | langchain-oci 0.3.2 / oci 2.186.0 | 67 | oci_chat | 明确推理服务根与 compartment/dialect |
| chatocimodeldeployment | langchain-oci 0.3.2 / oci 2.186.0 | 67 | oci_deployment | 明确部署根，固定 /predict 与 chat route |
| chatapplefoundationmodels | langchain-apple-foundation-models 0.2.0 / apple-foundation-models 0.2.2 | 35（Mac） | apple_foundation | local://apple-foundation-models；仅 system 模型 |
| chatkalibr | langchain-kalibr 0.1.0 / kalibr 1.14.4 | 59 | kalibr_router | 明确 Intelligence 根、tenant/goal/候选模型引用 |
| spendguardchatmodel | spendguard-sdk 0.6.1 | 46 | spendguard | local://spendguard；明确本地 Unix socket 和模型引用 |


NVIDIA 依赖固定版本构造钩子，安装计划和运行时均拒绝其他版本；更新需重新审核，不可仅替换版本号。

示例地址不自动填写。Fireworks 原生 SDK 添加 `/v1`，应使用 `/inference` 根；Perplexity 两种协议分别调用 `/chat/completions` 和 `/v1/responses`，不会自动切换。Groq 的 SDK 自带 `/openai/v1`，base_url 应为服务根；Google 固定 Developer API `v1beta`，不自动选择 Vertex AI 或读取 ADC。Ollama 需要用户事先准备服务及模型，安装器不下载权重。Qwen/QwQ 使用同包的两个原生类，仍各自绑定明确环境身份。

OpenRouter 锁使用 openrouter 0.11.46，Google 使用 google-genai 2.23.0，Ollama 使用 ollama 0.6.2；根包约束与完整哈希锁共同确定传递依赖，不直接安装某个 SDK 的任意最新版本。核心 requirements.lock.txt/uv.lock 不因此变更。

环境位于服务数据目录的 provider-runtimes/sdk_<digest>/environment。引用绑定整份计划，manifest 在安装及导入验证成功后原子发布。重复安装同一已完成计划复用环境；中断的半成品不可执行，重试只清理该引用对应的服务自有半成品。已完成环境不被升级命令原地覆盖；更换锁意味着新引用。

## Provider 配置

通过原有 Provider POST/PATCH 保存，以下是 definition 示例。sdk_runtime_ref 使用安装命令的真实输出；不接受任意 Python 路径或 SDK 导入路径。

```json
{
  "name": "deepseek-native",
  "integration_id": "chatdeepseek",
  "sdk_runtime_ref": "sdk_f7738f13c37b29c77ac5db0ac8df25c859fcdeec43587f2042782c9fbff27d43",
  "protocol": "openai_chat",
  "base_url": "https://api.deepseek.com",
  "credential_ref": "replace-with-your-credential-id",
  "model_profiles": [{
    "name": "replace-with-your-model-name",
    "context_window_tokens": 32768,
    "max_output_tokens": 4096,
    "vision": true,
    "tool_calling": true,
    "structured_output": false,
    "reasoning": true,
    "reasoning_effort": "high"
  }]
}
```

模型名、窗口、图片和思考能力由用户根据自己的端点设置；示例不承诺某个真实 DeepSeek 模型拥有这些能力。目录静态多模态标记不会覆盖用户设置。原生适配器或端点不支持时保留真实失败，不静默改参数。

环境缺失、损坏、平台不符或解释器缺失时，Provider 读回包含 sdk_runtime_unavailable 诊断，实际派发失败。安装环境不会自动创建或启用 Provider。sdk_runtime_ref 纳入运行冻结及项目激活指纹；更换引用后必须按原授权规则重新启用，旧运行不会被重定向。

## 运行与恢复边界

- 启动 worker 前先复核 Provider 授权；每个实际 HTTP 请求仍再次复核目标、状态和凭据。worker 不接收服务解析的 API key，HTTP 由原有核心客户端发送。只允许所选适配器的精确聊天 POST；Google/Ollama 原生发现另限于 models/tags GET。Google 使用 X-Goog-Api-Key，其余按所选协议处理；剥离 worker 的占位鉴权头。
- 内部通信使用临时本机连接与随机认证值；它不属于客户端配对 API。worker 的环境不继承 Provider 密钥或安装代理，用户配置目录指向临时目录，关闭自动 tracing。同步 HTTP 被拒绝。
- 复用 NativeExecutor 的进程树所有权。模型取消、生成器关闭和模型作用域关闭会收束 HTTP 与 worker；当前每次模型调用启动一个进程，启动时间计入调用超时，尚未实现常驻进程池或本地大模型复用。
- 消息使用 JSON，保留正文、图片、公开 reasoning、工具调用 ID/参数增量、响应元数据和用量，不使用 pickle 或 default=str。ToolMessage.artifact 留在核心服务，只有原生模型可见内容传入 worker；不会因内部产物不可 JSON 序列化而阻止调用。
- SDK 异常优先按原生继承关系映射；未采用新版 LangChain 错误类型的 SDK 仅转发公开 HTTP 状态码，用于限流、认证、权限、无效请求、未找到及服务端错误分类。错误正文不出 worker，核心权限拒绝保留原始 ServiceError。内部重试关闭；Google 用 max_retries=1 表示一次尝试，避免其 0 值恢复默认重试。
- 单个内部 JSON 帧上限 32 MiB，worker 的 stdout/stderr 累计上限 256 KiB；响应块分段转发，避免等整份响应结束才显示文本。HTTP 和 SDK 私有日志不当作模型回答发布。

## 验证与限制

使用实际下载并校验的 39 个 wheel 安装独立环境，验证重复安装复用。首次无代理安装在本机网络条件下超时，没有发布 manifest；显式选择代理后同一计划成功，半成品得到受控替换。

实际 worker 通过模拟 HTTP Provider 验证文本/图片、公开 reasoning、用量、工具循环、结构化输出、限流/上下文溢出/超时、权限拒绝、提前流式输出和取消；完整 FastAPI 对话与 Context 读回也已验证。核心 SDK 与 worker SDK 使用不同版本，检查点和业务存储始终由核心进程持有。

I07m3c 已实际安装七个新增环境，并对全部新增接入验证图片/强度/输出上限、工具循环、结构化结果、撤销、取消和原生限流；Gemini/Ollama 的发现使用官方 SDK，Groq 的模型列表复用现有受控 OpenAI 列表客户端并采用正确原生前缀。完整 HTTP 路径验证新协议的运行、用量、Context、后台发现和缓存读回。

结构化输出继续使用原生参数：OpenRouter 的 reasoning.effort、Google 的 thinking 配置与 responseJsonSchema、Ollama 的 think/format/num_ctx/num_predict。Groq 原生 JSON Schema 模式不流式返回，桥接在收到完整 AIMessage 后转换为单个结果块，保留用量和内容，不伪造逐 token 输出。

这些结果不等于真实云账号或本机 Ollama 推理服务联调，不证明 LangChain 0.3 或其他 64 项接入已经兼容，也不表示 macOS/Linux 已验收。自动依赖解析、更多平台锁、其他特殊工厂及完整发布验收继续由 I07m2b–m4 承接。精确验证数量和提交见[能力文档末尾记录](../core-service/capability-evolution.md#10-能力与-api-变更记录持续追加)。

框架依据通过 LangChain MCP 查询：[ChatGroq](https://reference.langchain.com/python/langchain-groq/langchain_groq/chat_models/ChatGroq)、[ChatGoogleGenerativeAI](https://reference.langchain.com/python/langchain-google-genai/langchain_google_genai/chat_models/ChatGoogleGenerativeAI)、[ChatOllama](https://reference.langchain.com/python/langchain-ollama/langchain_ollama/chat_models/ChatOllama)。同时检查锁内实际 wheel 源码并执行原生客户端，不根据类名猜测 HTTP 路径或 JSON 参数。


I07m3d 更新：四个新增环境均实际安装；151 个不同定向场景分批通过，新增五个条目/协议 HTTP 运行、Context 和 Perplexity 公开 reasoning 历史读回已核验，实际 wheel 包含四份锁及内容辅助模块。核心依赖仍未升级，尚未接通的目录项为 60。Fireworks 和 Perplexity 通过各自 SDK 公共客户端参数注入受控 HTTP；Together/Fireworks 公开 reasoning、Perplexity 图片格式的锁定版本缺口已做局部兼容。此前段落中的 SDK 数量和“其他 64 项”保留原批次含义，当前范围以本页顶部和最新记录为准。

I07m3h 更新：四份新增锁共 48/41/40/44 个 wheel，已实际安装。AIMLAPI/Featherless 使用 LangChain Core 0.3.86 与 langchain-openai 0.3.35，Crusoe/Doubleword 使用 1.6.3/1.6.2；均使用 OpenAI 2.54.0。首批旧版本消息、Schema 根客户端及公开 reasoning 兼容经实际进程验证，核心依赖不变。154 个不同定向场景通过；其他旧 SDK 组合、自动解析和平台锁仍未完成。当前数量以顶部及能力清单为准。

I07m3i 更新：接入 Hubris、OpenZoo、Brainiall、Duel、NetMind、Neuralwatt、Thalam、GreenNode、EmpirioLabs、Telnyx，十份 Windows x64/Python 3.12 完整锁已实际安装；Duel/NetMind 复用隔离 LangChain 0.3，Telnyx 使用原生 OpenAI 1.109.1 依赖组合，核心依赖不变。当前 45 available / 38 pending、34 个 SDK worker、48 种条目/协议组合。NetMind 和 GreenNode 分别有 122/69 个 wheel；大依赖仅按需安装，未启动额外服务。其他接入锁分别有 39–41 个 wheel；全部版本、消息兼容和真实环境限制见[本批说明](expanded-community-sdk.md)。

I07m3j 更新：Apertis、Amazon Nova、Sarvam 三种专用客户端、三份 Windows 完整锁已实际安装；公开思考、分片并行工具、Sarvam 认证/消息、Apertis 错误状态与版本约束已接入，缺失或矛盾用量不补零、不重复结算。当前 48 available / 35 pending、37 个 SDK worker、51 种条目/协议组合。Apertis 与 Sarvam 同时校验集成包和底层 SDK 版本；Nova 的独立 API key 与 Bedrock 分开。具体根地址、用量一致性、模型发现和真实环境限制见[本批说明](native-client-sdk.md)。

I07m2c 更新：AzureChatOpenAI 已在核心依赖中接通，当前 49 available / 34 pending；独立 worker 与 Windows 安装锁仍为 37 项，不需要新增下载。显式部署/API 版本、API Key、原生 Agent 和 API 兼容性见[Azure 接入](azure-openai.md)。

I07m3k 更新：ModelScopeChatEndpoint 已接入，当前 50 available / 33 pending、38 个独立 SDK worker。真实包名为 langchain-modelscope-integration，固定 68 包安装锁和辅助依赖，避免本地 pipeline 导入；见[ModelScope 说明](modelscope-sdk.md)。

I07m2d：1Claw Shroud 复用核心客户端，不需 SDK 安装，使用 Agent API Key 和类型化上游配置；当前 51 available / 32 pending。见[Shroud 接入](shroud-provider.md)。

I07m3l：Interfaze 原生接入和公开边带保留已验证，当前 52 available / 31 pending、39 个 SDK worker，见[接入说明](interfaze-sdk.md)。

I07m3m 新增 Writer/Yutori 原生接入，36/49 包完整锁已安装；专用模型列表、图像/工具/用量兼容见[接入说明](writer-yutori-sdk.md)。

I07m3n 接入 Hugging Face 远端原生推理，依赖/图片/工具/Schema/传输边界见[接入说明](huggingface-sdk.md)。

I07m3o：LiteLLM 独立原生接入和模型/协议/用量边界见[接入说明](litellm-sdk.md)。

I07m3p：Cohere 原生 V2、思考开关、完整工具参数和模型分页见[接入说明](cohere-sdk.md)；API rc.55 的协议枚举迁移见[兼容性记录](../../reference/api/breaking-changes.md)。

I07m3q：同步原生 SDK 的线程传输底座已完成，默认关闭、逐适配器启用；原生执行器与关闭/并发边界见[说明](synchronous-sdk.md)。

I07m3r：AI21 固定版本、同步原生客户端及能力边界见[接入说明](ai21-sdk.md)。

I07m3s：Pipeshift 固定版本、同步原生客户端及能力边界见[接入说明](pipeshift-sdk.md)。

I07m2e：Cloudflare Workers AI 固定版本、同步原生客户端及能力边界见[接入说明](cloudflare-sdk.md)。

2026-09-15 I07h2：Cloudflare 官方账号级模型发现已完成，33 项不同场景通过；API rc.56、60/23 目录数量不变，发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备）。见[说明](../core-service/features/cloudflare-discovery.md)。

I07m3t：DigitalOcean Gradient 固定版本、同步原生客户端及能力边界见[接入说明](gradient-sdk.md)。


2026-09-15 I07m3u：AlephantAI 原生 SDK、42 包 Windows 完整锁已安装；15 项原生/HTTP 场景和 22 项目录/契约回归通过。目录 83 available / 0 pending、49 SDK、65 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-15 I07m3v：KServe 与 Parallel 原生接入。30 项原生/HTTP、32 项参数/来源/版本和 22 项目录契约回归通过。 目录 64 available / 19 pending、51 SDK、67 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-15 I07m3w：PredictionGuard 原生参数与完整流式接入。32 项原生/HTTP/参数/用量/版本场景和 24 项目录与共享适配回归通过。 目录 65 available / 18 pending、52 SDK、68 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-15 I07m3x：Xinference 远端原生客户端接入。31 项原生/HTTP/参数/版本场景和 22 项目录契约回归通过。 目录 66 available / 17 pending、53 SDK、69 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3y：Diffbot RAG Chat 原生接入。31 项原生/HTTP/参数/用量/版本场景和 22 项目录契约回归通过。 目录 67 available / 16 pending、54 SDK、70 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3z：SeekrFlow 原生请求与模型列表。31 项原生/HTTP/参数/版本、5 项专用列表和 33 项模型发现/目录契约回归通过。 目录 68 available / 15 pending、55 SDK、71 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


## 2026-09-16：安装器修复

2026-09-16 I27d：固定 pip 26.2.1，通过 --python 管理不含 pip 的独立环境，修复版本式 extras 的安装失败。37 项定向验证、真实本地 wheel 安装及实际 SDK 依赖解析通过；其余核心锁定包版本未改变。

见[固定安装工具链](installer-toolchain.md)。未运行完整服务套件；剩余 15 项原生接入、最终联合回归和发布验证继续。


2026-09-16 I07m3aa：Azure AI 当前原生类接入。35 项原生/HTTP/参数/版本/结构化流场景和 22 项目录契约回归通过。 目录 69 available / 14 pending、56 SDK、72 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3ab：Databricks 明确端点原生接入。33 项原生/HTTP/参数/版本/工作区隔离场景和 22 项目录契约回归通过。 目录 70 available / 13 pending、57 SDK、73 条目/协议组合；API rc.56、151 操作/113 路径/305 Schema 不变。


2026-09-16 I07m3ac：Abso 明确双模型路由。24 项原生/HTTP/路由/用量/版本场景及 22 项目录契约回归通过。 目录 71 available / 12 pending、58 SDK、74 条目/协议组合；API rc.57 新增 AbsoOptions；151 操作/113 路径不变，306 Schema。


2026-09-16 I07m3ad：Contextual 原生 Generate 接入。18 项原生/HTTP/版本/自定义端点场景及 22 项目录契约回归通过。 目录 72 available / 11 pending、59 SDK、75 条目/协议组合；API rc.58 新增 contextual_generate；151 操作/113 路径/306 Schema 不变。


2026-09-16 I07m3ae：RunPod 原生队列端点接入。27 项原生/HTTP/版本/任务边界场景及 22 项目录契约回归通过。 目录 73 available / 10 pending、60 SDK、76 条目/协议组合；API rc.59 新增 runpod_jobs；151 操作/113 路径/306 Schema 不变。


2026-09-16 I07m3af：Kinetica 原生 SQLAssist 接入。11 项原生/HTTP/版本场景、14 项协议/错误回归及 22 项目录契约回归通过。 目录 74 available / 9 pending、61 SDK、77 条目/协议组合；API rc.60 新增 kinetica_sql；151 操作/113 路径/306 Schema 不变。


2026-09-16 I07m3ag：Vertex Gemini/Anthropic 明确云目标接入。22 项原生场景、19 项 HTTP/协议/错误/版本回归及 22 项目录契约回归通过。 目录 76 available / 7 pending、63 SDK、79 条目/协议组合；API rc.61 新增 VertexOptions 和两个协议；151 操作/113 路径不变，307 Schema。


2026-09-16 I07m3ah：Bedrock 原生 Converse 接入。17 项原生/错误场景、5 项 HTTP/协议/版本回归及 22 项目录契约回归通过。 目录 77 available / 6 pending、64 SDK、80 条目/协议组合；API rc.62 新增 BedrockOptions 和协议；151 操作/113 路径不变，308 Schema。


2026-09-16 I07m3ai：Watsonx 原生接入与 IAM 认证。14 项原生/错误/分页场景、8 项 IAM 场景、10 项配置/API 场景及 22 项目录契约回归通过。 目录 78 available / 5 pending、65 SDK、81 条目/协议组合；API rc.63 新增 WatsonxOptions 和协议；151 操作/113 路径不变，309 Schema。


2026-09-16 I07m3aj：OCI 原生推理与独立签名。18 项原生/签名/错误/Schema 场景、8 项配置/API 场景及 22 项目录契约回归通过。 目录 80 available / 3 pending、67 SDK、83 条目/协议组合；API rc.64 新增 OCIOptions 和两种协议；151 操作/113 路径不变，310 Schema。


2026-09-16 I07m3ak：Apple 本机模型与外部工具执行桥接。9 项适配层场景、5 项配置/平台场景及 22 项目录契约回归通过；Mac 原生运行待用户实机验收。 目录 81 available / 2 pending、68 SDK、84 条目/协议组合；API rc.65 新增本机协议与 URI；151 操作/113 路径/310 Schema 不变。


2026-09-16 I07m3al：Kalibr 与 SpendGuard 包装型 Provider。5 项 Kalibr 原生场景、4 项已安装 SpendGuard SDK/Sidecar 方法替身场景、5 项冻结解析场景、3 项 HTTP 场景及 22 项目录契约回归通过。 目录 83 available / 0 pending、70 SDK、86 条目/协议组合；API rc.66 新增包装选项和两种协议；151 操作/113 路径不变，312 Schema。
