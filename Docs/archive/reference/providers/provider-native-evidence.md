---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 前 33 个聊天模型集成核验

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


2026-09-15 I07m3p：ChatCohere 已通过独立原生 V2 SDK 接通，思考/工具/模型列表边界见[接入说明](../../history/providers/cohere-sdk.md)；下方保留初始盘点。

2026-09-15 I07m3o：ChatLiteLLM 已接通明确的 OpenAI 兼容 Chat 路线，详见[接入说明](../../history/providers/litellm-sdk.md)；下方保留初始盘点。

2026-09-15 I07m3n：ChatHuggingFace 远端执行已接通，当前构造及验收见[实现说明](../../history/providers/huggingface-sdk.md)；下方保留初始盘点。

2026-09-14 I07m2c 补充：AzureChatOpenAI 已复用核心依赖接通传统日期版本部署 API，API Key/原生 Agent/图片/强度/用量验证见[Azure 接入](../../history/providers/azure-openai.md)；Entra 和管理端部署发现仍未接入。下方保留原始目录证据。

2026-09-14 I07m3g 补充：NVIDIA 1.4.3 的受控构造/传输、标准消息和版本锁已接入，见[NVIDIA 说明](../../history/providers/nvidia-sdk.md)。下方保留原始构造证据。

2026-09-14 I07m3f 补充：MistralAI、Baseten 运行接入及 NVIDIA 构造/传输待办见[本批说明](../../history/providers/mistral-baseten-clova.md)；下方保留原始证据。

2026-09-14 I07m3e 补充：Cerebras、SambaNova 和 Upstage 的精确 SDK、原生客户端、内容兼容和 Windows 锁见[新增适配](../../history/providers/additional-sdk-adapters.md)。以下保留原始目录核验记录。

2026-09-14 补充：Fireworks、Together、xAI 和 Perplexity 的实际 SDK、HTTP 注入、图片/公开 reasoning 补充及 Windows 安装锁见[I07m3d 接入说明](../../history/providers/partner-sdk-adapters.md)。下方 JSON 保留初始构造证据；当前可执行协议和特殊客户端构造以已实现说明与目录为准。

核验日期：2026-09-13。范围为官方 `All chat models` 表从 `AzureChatOpenAI` 到 `ChatUpstage` 的 33 个目录项。使用 `docs-langchain` MCP 核对目录、`reference-langchain` MCP 核对公开符号，并用官方集成详情、上游源码和维护者 PyPI 页面补充缺失信息。

以下 JSON 是注册表的输入建议，不是安装验证结果。字段只表示对应构造参数名称；`null` 表示没有已核实的通用单字段映射，必须参考特殊工厂说明。`entry` 保留目录原名，`class` 为建议调用的当前真实类。`special_factory` 是本文的实现标签，不是上游 API。普通 HTTP 集成无需在本机安装推理服务器。能力应由实际模型与用户设置决定，目录的多模态 `false` 不可作为硬性拒绝依据。

## 可供注册表读取的字段

```json
[
{"entry":"AzureChatOpenAI","package":"langchain-openai","module":"langchain_openai","class":"AzureChatOpenAI","model_field":"azure_deployment","output_field":"max_tokens","base_url_field":"azure_endpoint","credential_field":"api_key","credential_env":"AZURE_OPENAI_API_KEY","special_factory":"azure_openai","source":"https://docs.langchain.com/oss/python/integrations/chat/azure_chat_openai"},
{"entry":"ChatOpenAI","package":"langchain-openai","module":"langchain_openai","class":"ChatOpenAI","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"OPENAI_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/openai"},
{"entry":"vLLM","package":"langchain-openai","module":"langchain_openai","class":"ChatOpenAI","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":null,"special_factory":"vllm_openai_protocol","source":"https://docs.langchain.com/oss/python/integrations/chat/vllm"},
{"entry":"ChatAnthropicVertex","package":"langchain-google-vertexai","module":"langchain_google_vertexai.model_garden","class":"ChatAnthropicVertex","model_field":"model_name","output_field":"max_tokens","base_url_field":"api_endpoint","credential_field":"credentials","credential_env":"GOOGLE_APPLICATION_CREDENTIALS","special_factory":"google_credentials","source":"https://docs.langchain.com/oss/python/integrations/chat/google_anthropic_vertex"},
{"entry":"ChatVertexAI","package":"langchain-google-vertexai","module":"langchain_google_vertexai","class":"ChatVertexAI","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"credentials","credential_env":"GOOGLE_APPLICATION_CREDENTIALS","special_factory":"google_credentials","source":"https://docs.langchain.com/oss/python/integrations/chat/google_vertex_ai"},
{"entry":"ChatAnthropic","package":"langchain-anthropic","module":"langchain_anthropic","class":"ChatAnthropic","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"ANTHROPIC_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/anthropic"},
{"entry":"ChatAnthropicTools","package":"langchain-anthropic","module":"langchain_anthropic","class":"ChatAnthropic","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"ANTHROPIC_API_KEY","special_factory":"removed_class_alias","source":"https://docs.langchain.com/oss/python/integrations/chat/anthropic_functions"},
{"entry":"ChatGoogleGenerativeAI","package":"langchain-google-genai","module":"langchain_google_genai","class":"ChatGoogleGenerativeAI","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"GOOGLE_API_KEY","special_factory":"google_genai","source":"https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai"},
{"entry":"ChatBedrock","package":"langchain-aws","module":"langchain_aws","class":"ChatBedrock","model_field":"model_id","output_field":"max_tokens","base_url_field":"endpoint_url","credential_field":null,"credential_env":null,"special_factory":"aws_credentials","source":"https://docs.langchain.com/oss/python/integrations/chat/bedrock"},
{"entry":"ChatOllama","package":"langchain-ollama","module":"langchain_ollama","class":"ChatOllama","model_field":"model","output_field":"num_predict","base_url_field":"base_url","credential_field":null,"credential_env":null,"special_factory":"ollama_client_kwargs","source":"https://docs.langchain.com/oss/python/integrations/chat/ollama"},
{"entry":"ChatDatabricks","package":"databricks-langchain","module":"databricks_langchain","class":"ChatDatabricks","model_field":"endpoint","output_field":"max_tokens","base_url_field":null,"credential_field":null,"credential_env":"DATABRICKS_TOKEN","special_factory":"databricks_environment","source":"https://docs.langchain.com/oss/python/integrations/chat/databricks"},
{"entry":"ChatGroq","package":"langchain-groq","module":"langchain_groq","class":"ChatGroq","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"GROQ_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/groq"},
{"entry":"ChatHuggingFace","package":"langchain-huggingface","module":"langchain_huggingface","class":"ChatHuggingFace","model_field":null,"output_field":"max_tokens","base_url_field":null,"credential_field":null,"credential_env":"HUGGINGFACEHUB_API_TOKEN","special_factory":"huggingface_endpoint","source":"https://docs.langchain.com/oss/python/integrations/chat/huggingface"},
{"entry":"ChatLiteLLM","package":"langchain-litellm","module":"langchain_litellm","class":"ChatLiteLLM","model_field":"model","output_field":"max_tokens","base_url_field":"api_base","credential_field":"api_key","credential_env":null,"special_factory":"litellm_provider","source":"https://docs.langchain.com/oss/python/integrations/chat/litellm"},
{"entry":"AzureAIChatCompletionsModel","package":"langchain-azure-ai","module":"langchain_azure_ai.chat_models","class":"AzureAIChatCompletionsModel","model_field":"model","output_field":"max_tokens","base_url_field":"endpoint","credential_field":"credential","credential_env":null,"special_factory":"azure_ai_credential","source":"https://docs.langchain.com/oss/python/integrations/chat/azure_ai"},
{"entry":"ChatFireworks","package":"langchain-fireworks","module":"langchain_fireworks.chat_models","class":"ChatFireworks","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"FIREWORKS_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/fireworks"},
{"entry":"ChatMistralAI","package":"langchain-mistralai","module":"langchain_mistralai.chat_models","class":"ChatMistralAI","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"MISTRAL_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/mistralai"},
{"entry":"ChatOpenRouter","package":"langchain-openrouter","module":"langchain_openrouter","class":"ChatOpenRouter","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"OPENROUTER_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/openrouter"},
{"entry":"ChatCohere","package":"langchain-cohere","module":"langchain_cohere","class":"ChatCohere","model_field":"model","output_field":null,"base_url_field":"base_url","credential_field":"cohere_api_key","credential_env":"COHERE_API_KEY","special_factory":"cohere_invoke_limit","source":"https://docs.langchain.com/oss/python/integrations/chat/cohere"},
{"entry":"ChatXAI","package":"langchain-xai","module":"langchain_xai","class":"ChatXAI","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"XAI_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/xai"},
{"entry":"ChatNVIDIA","package":"langchain-nvidia-ai-endpoints","module":"langchain_nvidia_ai_endpoints","class":"ChatNVIDIA","model_field":"model","output_field":"max_completion_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"NVIDIA_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/nvidia_ai_endpoints"},
{"entry":"ChatDeepSeek","package":"langchain-deepseek","module":"langchain_deepseek","class":"ChatDeepSeek","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"DEEPSEEK_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/deepseek"},
{"entry":"ChatWatsonx","package":"langchain-ibm","module":"langchain_ibm","class":"ChatWatsonx","model_field":"model_id","output_field":"max_completion_tokens","base_url_field":"url","credential_field":"api_key","credential_env":"WATSONX_API_KEY","special_factory":"watsonx_scope","source":"https://docs.langchain.com/oss/python/integrations/chat/ibm_watsonx"},
{"entry":"ChatPerplexity","package":"langchain-perplexity","module":"langchain_perplexity","class":"ChatPerplexity","model_field":"model","output_field":"max_tokens","base_url_field":null,"credential_field":"pplx_api_key","credential_env":"PPLX_API_KEY","special_factory":"perplexity_client","source":"https://docs.langchain.com/oss/python/integrations/chat/perplexity"},
{"entry":"ChatCerebras","package":"langchain-cerebras","module":"langchain_cerebras","class":"ChatCerebras","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"CEREBRAS_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/cerebras"},
{"entry":"ChatBaseten","package":"langchain-baseten","module":"langchain_baseten","class":"ChatBaseten","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"BASETEN_API_KEY","special_factory":"baseten_deployment","source":"https://docs.langchain.com/oss/python/integrations/chat/baseten"},
{"entry":"ChatOCIGenerativeAI","package":"langchain-oci","module":"langchain_oci","class":"ChatOCIGenAI","model_field":"model_id","output_field":null,"base_url_field":"service_endpoint","credential_field":null,"credential_env":null,"special_factory":"oci_genai","source":"https://docs.langchain.com/oss/python/integrations/chat/oci_generative_ai"},
{"entry":"ChatOCIModelDeployment","package":"langchain-oci","module":"langchain_oci","class":"ChatOCIModelDeployment","model_field":null,"output_field":null,"base_url_field":"endpoint","credential_field":null,"credential_env":null,"special_factory":"oci_model_deployment","source":"https://docs.langchain.com/oss/python/integrations/chat/oci_data_science"},
{"entry":"ChatTogether","package":"langchain-together","module":"langchain_together","class":"ChatTogether","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"TOGETHER_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/together"},
{"entry":"ChatSambaNova","package":"langchain-sambanova","module":"langchain_sambanova","class":"ChatSambaNova","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"SAMBANOVA_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/sambanova"},
{"entry":"ChatQwen","package":"langchain-qwq","module":"langchain_qwq","class":"ChatQwen","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"DASHSCOPE_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/qwen"},
{"entry":"ChatQwQ","package":"langchain-qwq","module":"langchain_qwq","class":"ChatQwQ","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"DASHSCOPE_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/qwq"},
{"entry":"ChatUpstage","package":"langchain-upstage","module":"langchain_upstage","class":"ChatUpstage","model_field":"model","output_field":"max_tokens","base_url_field":"base_url","credential_field":"api_key","credential_env":"UPSTAGE_API_KEY","special_factory":null,"source":"https://docs.langchain.com/oss/python/integrations/chat/upstage"}
]
```

## 必须单独处理的构造路径

| 标签 | 已核实要求和映射 |
| --- | --- |
| `azure_openai` | `azure_deployment` 才决定路由，`model` 只用于计数与追踪。传统 API 需要 `api_version`，端点用 `azure_endpoint`。密钥可传 `api_key`；Entra 支持 `azure_ad_token` 或 `azure_ad_token_provider`，后者是运行时 callable。新的 Azure `/openai/v1/` 路径官方推荐普通 `ChatOpenAI(model=<deployment>, base_url=..., api_key=...)`；它与传统类不能只替换类名。 |
| `vllm_openai_protocol` | 目录项没有独立 SDK 类；官方示例明确使用 `ChatOpenAI`，服务器地址通常含 `/v1`。鉴权取决于服务端配置。无需把 `vllm` 包加入 CoreService worker 依赖。此项是协议接入。 |
| `google_credentials` | `ChatAnthropicVertex` 需 `project`、`location`，模型用 `model_name`；显式令牌可传 `access_token`，凭据可传 `google.auth.credentials.Credentials`。其上限字段 `max_output_tokens` 的别名是 `max_tokens`；客户端使用 `api_endpoint` 作 URL。官方安装示例额外列出 `anthropic[vertex]`。`ChatVertexAI` 使用 ADC、`GOOGLE_APPLICATION_CREDENTIALS` 路径或 `credentials` SDK 对象，也支持 `project`、`location`。SDK 凭据对象应在 worker 内由配置创建，不能直接序列化为数据库 JSON。 |
| `removed_class_alias` | 官方声明 `ChatAnthropicTools` workaround 已弃用，转用 `ChatAnthropic`，最低迁移版本说明为 `langchain-anthropic>=0.1.15`。历史类路径为 `langchain_anthropic.experimental.ChatAnthropicTools`，历史额外依赖 `defusedxml`。本次上游 `experimental.py` 已无该类。注册表建议保留旧目录名，明确别名到 `ChatAnthropic`，不再尝试导入已移除类。 |
| `google_genai` | `langchain-google-genai>=4.0.0` 支持 Gemini Developer API 与 Vertex。`api_key` 对应 `GOOGLE_API_KEY`，后备 `GEMINI_API_KEY`。`vertexai` 显式指定后端；否则环境变量、`credentials`、`project` 会影响自动选择。Vertex 支持 `project`、`location`、ADC 或 service-account `Credentials`。当前官方文档直接支持 `base_url`、`additional_headers`、`max_tokens`。不要硬编码地区默认值：文档与 API Reference 的默认值描述存在差异，应由 SDK 或用户决定。 |
| `aws_credentials` | `ChatBedrock` 的公开 `BedrockBase` 字段包含 `region_name`、`credentials_profile_name`、`aws_access_key_id`、`aws_secret_access_key`、`aws_session_token`、`client` 和 `config`。可使用 boto3 默认凭据链；`config` 为 SDK 配置对象。不能把一般 API key 填入 AWS secret key。模型 ID / ARN 用 `model_id`；需要时显式提供 `provider`。目录详情现在主要展示 `ChatBedrockConverse`，但 `ChatBedrock` 本身仍存在；两者不能不加说明地混同。 |
| `ollama_client_kwargs` | 连接已运行 Ollama 服务；本地模型需先存在。输出上限为 `num_predict`。公开字段有 `client_kwargs`、`sync_client_kwargs`、`async_client_kwargs`，没有通用 `api_key` 构造字段。本次未进一步核实代理鉴权字典的确切形状，不应将 API key 静默丢弃。 |
| `databricks_environment` | `endpoint` 是模型 Serving endpoint 名称，不是 HTTP URL。`DATABRICKS_HOST` 是 workspace URL，`DATABRICKS_TOKEN` 是外部调用凭据；Databricks 内可用平台已有认证。详情页只核实了这套环境认证，直接 constructor host/token 字段未核实，因此保留 null。应在隔离 worker 的环境或正式 SDK client 中配置。Serving endpoint 需支持兼容聊天消息格式并有查询权限。 |
| `huggingface_endpoint` | 官方稳定路径为 `HuggingFaceEndpoint(repo_id=<model>, endpoint_url=<optional dedicated URL>, huggingfacehub_api_token=<token>, max_new_tokens=<limit>, task="text-generation", ...)` 后包装 `ChatHuggingFace(llm=...)`。实际实现应按仓库模型或独立 endpoint 的选择传入相应字段，避免无依据地同时传两者。外层有 `max_tokens`，当前源码会继承内部 `max_new_tokens`；外层也可显式设置。`provider` 是 Hugging Face inference provider 名称。初始化可能解析模型 ID 和下载 tokenizer；本地 `HuggingFacePipeline` 是另一路径并有额外推理依赖，不能假装与远程 endpoint 相同。 |
| `litellm_provider` | `ChatLiteLLM` 直接接受 `model`、`api_key`、`api_base`、`custom_llm_provider` 及 provider 特定字段。鉴权随被路由 provider 而变。`ChatLiteLLMRouter` 属于额外路由构造路径，需要先创建 `litellm.Router(model_list=...)`，不能把 router 字典直接当成 SDK 对象；该 Router 不是此 33 项中的独立目录项。 |
| `azure_ai_credential` | `credential` 可为字符串、`AzureKeyCredential` 或 `TokenCredential`。端点用 `endpoint`，公共多模型端点可需 `model`，专用单模型端点可省略。另有 `api_version`、`client_kwargs`。API Reference 已标记此类弃用，推荐 `AzureAIOpenAIApiChatModel`；本文保留实际仍存在的旧类构造路径，迁移到新类需独立字段兼容检查。 |
| `cohere_invoke_limit` | `ChatCohere` / `BaseCohere` 的公开构造字段没有 `max_tokens`；源码 `_default_params` 也不包含它，但生成路径将调用 kwargs 交给 Cohere API。上限应通过调用 kwargs / bind 参数传入并确认工作流保留，而不是未经核实地作为 constructor 参数。`model`、`temperature`、`base_url`、`cohere_api_key` 是公开字段。 |
| `watsonx_scope` | `model_id` 表示基础模型，`deployment_id` 表示部署。需要服务 `url` 与对应 `project_id` 或 `space_id`；云端通常 `api_key`，私有平台还可能用 `token`、`username`、`password`、`instance_id`、`version`。输出参数可直接 `max_completion_tokens`，或用 `params` 字典 / `TextChatParameters`；源码确认 `params` 接受字典，因此基础实现不必构造 SDK 参数对象。旧 `apikey` / `WATSONX_APIKEY` 已弃用。 |
| `perplexity_client` | 当前原生类没有公开 `base_url` 字段，源码默认 client 构造也未传它；不可将 endpoint 直接当普通 kwargs。有 `client` / `async_client` 注入点，若要自定义 endpoint，必须验证 Perplexity SDK 配置并在 worker 构建两个 client；本次该 SDK constructor 未核实。`pplx_api_key` 是已核实凭据字段。 |
| `baseten_deployment` | 普通 Model APIs 用 `model`；专用部署用 `model_url`，它优先于 `base_url`，支持 `/predict`、`/sync`、`/sync/v1` 规范化。直接 `api_key` 或 `baseten_api_key` 可用。源码明确拒绝 `openai_api_key` 和 `openai_api_base`；不要机械继承 OpenAI 字段名。环境的 URL 为 `BASETEN_BASE_URL`，旧后备 `BASETEN_API_BASE`。 |
| `oci_genai` | 目录旧名 `ChatOCIGenerativeAI` 当前映射 `langchain_oci.ChatOCIGenAI`。必备业务配置为 `model_id`、`service_endpoint`、`compartment_id`。输出上限和温度放在 `model_kwargs` 中。认证用 `auth_type`，值含 `API_KEY`、`SECURITY_TOKEN`、`INSTANCE_PRINCIPAL`、`RESOURCE_PRINCIPAL`；API key 在此指 OCI 签名密钥配置，默认 `~/.oci/config`，可传 `auth_profile` 和 `auth_file_location`，不是单个 bearer key。厂商名可用 `provider`。官方额外安装 `oci`。 |
| `oci_model_deployment` | 远程部署 `endpoint` 必需，使用 `model_kwargs={"max_tokens": ..., "temperature": ...}`；官方通用类示例无 model 字段，因此不映射顶层模型名。`default_headers={"route": "/v1/chat/completions"}` 是官方示例的路由配置。额外依赖 `oracle-ads`，认证可用 `ads.set_auth(...)` 或 `OCI_IAM_TYPE`、`OCI_CONFIG_PROFILE`、`OCI_CONFIG_LOCATION`。该类和专用 `ChatOCIModelDeploymentVLLM` 的 constructor 形状不同。 |

## 其余映射的交叉核验

- `ChatFireworks`、`ChatMistralAI`、`ChatXAI`、`ChatDeepSeek`、`ChatCerebras`、`ChatTogether`、`ChatSambaNova`、`ChatQwen`、`ChatQwQ`、`ChatUpstage` 的 `api_key` / `base_url` 别名由上游源码核实；普通字段及导入由 API Reference 或详情页核实。
- `ChatNVIDIA` 当前 API Reference constructor 直接展示 `max_completion_tokens`，同时还有 `max_tokens` 属性。本文选择明确 constructor 名称，避免依赖旧版名称；`api_key` 与 `nvidia_api_key` 均被列为支持参数。
- `ChatOpenRouter` 的 API Reference 明确将 `timeout` 说明为毫秒，与多数集成的秒不同；通用超时映射必须有单位，不能全体照抄数值。
- `ChatQwen` 和 `ChatQwQ` 都安装 `langchain-qwq`。凭据 `DASHSCOPE_API_KEY`，endpoint 可由 `DASHSCOPE_API_BASE` 配置；维护者说明默认国际站 endpoint，中国站账户应配置对应 endpoint。不要自动跨地区切换。
- `ChatSambaNova` 当前统一类覆盖 SambaCloud / SambaStack，后者通过 `base_url` 或 `SAMBANOVA_API_BASE` 指定部署。
- `ChatTogether` 的 API Reference 有一处写成 `OPENAI_API_KEY`，但源码明确读取 `TOGETHER_API_KEY`；以源码为准。

## 可复查的一手 API 与源码

以下链接是本次实际读取的补充证据。表中每个对象另附其官方集成说明链接。

- [AzureChatOpenAI API](https://reference.langchain.com/python/langchain-openai/langchain_openai/chat_models/azure/AzureChatOpenAI)、[ChatOpenAI API](https://reference.langchain.com/python/langchain-openai/langchain_openai/chat_models/base/ChatOpenAI)、[ChatAnthropic API](https://reference.langchain.com/python/langchain-anthropic/langchain_anthropic/chat_models/ChatAnthropic)。
- [Vertex Anthropic 源码](https://github.com/langchain-ai/langchain-google/blob/main/libs/vertexai/langchain_google_vertexai/model_garden.py)、[ChatVertexAI API](https://reference.langchain.com/python/langchain-google-vertexai/langchain_google_vertexai/chat_models/ChatVertexAI)、[Gemini API](https://reference.langchain.com/python/langchain-google-genai/langchain_google_genai/chat_models/ChatGoogleGenerativeAI)。
- [Anthropic 历史 experimental 源码](https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/anthropic/langchain_anthropic/experimental.py)、[BedrockBase API](https://reference.langchain.com/python/langchain-aws/langchain_aws/llms/bedrock/BedrockBase)、[ChatOllama API](https://reference.langchain.com/python/langchain-ollama/langchain_ollama/chat_models/ChatOllama)。
- [HuggingFaceEndpoint API](https://reference.langchain.com/python/langchain-huggingface/langchain_huggingface/llms/huggingface_endpoint/HuggingFaceEndpoint)、[ChatHuggingFace 源码](https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/huggingface/langchain_huggingface/chat_models/huggingface.py)、[LiteLLM API](https://reference.langchain.com/python/langchain-litellm/langchain_litellm/chat_models/litellm/ChatLiteLLM)。
- [Azure AI API](https://reference.langchain.com/python/langchain-azure-ai/langchain_azure_ai/chat_models/inference/AzureAIChatCompletionsModel)、[Azure credential 源码](https://raw.githubusercontent.com/langchain-ai/langchain-azure/main/libs/azure-ai/langchain_azure_ai/_resources.py)。
- [Cohere API](https://reference.langchain.com/python/langchain-cohere/langchain_cohere/chat_models/ChatCohere)、[BaseCohere API](https://reference.langchain.com/python/langchain-cohere/langchain_cohere/llms/BaseCohere)、[Cohere 请求参数源码](https://github.com/langchain-ai/langchain-cohere/blob/main/libs/cohere/langchain_cohere/chat_models.py)。
- [NVIDIA API](https://reference.langchain.com/python/langchain-nvidia-ai-endpoints/langchain_nvidia_ai_endpoints/chat_models/ChatNVIDIA)、[OpenRouter API](https://reference.langchain.com/python/langchain-openrouter/langchain_openrouter/chat_models/ChatOpenRouter)、[Watsonx API](https://reference.langchain.com/python/langchain-ibm/langchain_ibm/chat_models/ChatWatsonx)、[Watsonx 参数源码](https://raw.githubusercontent.com/langchain-ai/langchain-ibm/main/libs/ibm/langchain_ibm/chat_models.py)。
- [Perplexity 源码](https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/perplexity/langchain_perplexity/chat_models.py)、[Baseten 源码](https://github.com/basetenlabs/langchain-baseten/blob/main/libs/baseten/langchain_baseten/chat_models.py)、[OCI 导出](https://raw.githubusercontent.com/oracle/langchain-oracle/main/libs/oci/langchain_oci/chat_models/__init__.py)、[OCI GenAI 源码](https://raw.githubusercontent.com/oracle/langchain-oracle/main/libs/oci/langchain_oci/chat_models/oci_generative_ai.py)。
- [Fireworks 源码](https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/fireworks/langchain_fireworks/chat_models.py)、[Mistral 源码](https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/mistralai/langchain_mistralai/chat_models.py)、[xAI 源码](https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/xai/langchain_xai/chat_models.py)、[DeepSeek 源码](https://raw.githubusercontent.com/langchain-ai/langchain/master/libs/partners/deepseek/langchain_deepseek/chat_models.py)。
- [Cerebras 源码](https://raw.githubusercontent.com/langchain-ai/langchain-cerebras/main/libs/cerebras/langchain_cerebras/chat_models.py)、[Together 源码](https://raw.githubusercontent.com/langchain-ai/langchain-together/main/libs/together/langchain_together/chat_models.py)、[SambaNova 源码](https://raw.githubusercontent.com/sambanova/langchain-sambanova/main/langchain_sambanova/chat_models.py)、[Qwen 基类源码](https://github.com/yigit353/langchain-qwq/blob/main/langchain_qwq/base.py)、[Upstage 源码](https://raw.githubusercontent.com/langchain-ai/langchain-upstage/main/libs/upstage/langchain_upstage/chat_models.py)。

## 限制与未核实项

- 本次没有安装 SDK、解析全体包的依赖锁、运行真实付费模型、创建云端资源或提交代码。因此只能证明文档 / 源码字段，不能声称 33 个集成均已在项目目标 Python / Windows 版本可运行。
- 部分上游源码由网页缓存返回，时间从当天到数月前不等；必须在实际选定并锁定的 worker SDK 版本上检查字段。API Reference 常仅显示 `Class()` 而非完整 Pydantic constructor；本文结合属性和实际源码补齐，未核实项以 null 或文字说明保留。
- `databricks-langchain` 的 constructor 级 workspace host/token 注入，本次未获得一手源码确认。`ChatPerplexity` 自定义 endpoint 所需 SDK client constructor，本次未核实。Ollama 代理鉴权字典结构未核实。不可猜字段并将失败当作已支持。
- `langchain-qwq`、`langchain-sambanova`、`langchain-baseten` 的维护者 PyPI 页面注明 Python 3.10 起，且 `<4.0`；其余包的当前最低 Python 与全部平台约束未逐项核实。远程 vLLM 协议接入不要求 worker 安装服务器，因此服务器硬件 / OS 限制不应错误传播为客户端限制。
- `ChatVertexAI` 和 `AzureAIChatCompletionsModel` 仍可核实到类，但官方标记迁移 / 弃用；`ChatAnthropicTools` 已无现存类，本文明确映射现代类。若产品必须原封不动运行历史类，需要另行选择兼容历史依赖，不能默认宣称最新版可导入。
- 本文未添加任何 Deep Agents 依赖，也不将上游文档出现的可选示例纳入实现。

验证：核对目录 33 项、官方符号和特殊字段；仅文档产出，未运行测试或全量测试。
