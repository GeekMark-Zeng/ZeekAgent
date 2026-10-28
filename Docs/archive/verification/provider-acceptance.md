---
status: historical
reviewed: 2026-10-18
---

# Provider 真实账号验收矩阵

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


[验收步骤](core-service/user-acceptance.md#ua04模型与能力) · [能力目录](../overview/current-capabilities.md#providers)

目录修订 2026-09-16.15，共 83 项。代码接入均 available；下表只记录供应商真实服务/设备验收；除明确标注的 DeepSeek 局部验收外，其余待执行，不能用原生 SDK 加模拟 HTTP 的结果填“通过”。每个条目填写实际端点、模型、平台、SDK 引用、日期和脱敏结果；别名与共用协议可引用同一份证据，但须说明覆盖关系。

每个实际部署至少执行：文本与流结束、工具调用及结果续轮、模型支持时的图片/思考强度/Schema、用量或明确未知、取消、错误、凭据轮换/撤销、发现支持或明确 422。包装型另按 UA12，Apple 按 UA11，云身份按 UA05。服务商没有实现的模型能力记“不适用及原因”，而不是成功。

| 接入类型 | integration_id | 协议 | 环境/模型/证据 | 真实验收 |
|---|---|---|---|---|
| AzureChatOpenAI | azurechatopenai | openai_chat | 待填写 | 待执行 |
| ChatOpenAI | chatopenai | openai_chat, openai_responses | 待填写 | 待执行 |
| vLLM | vllm | openai_chat | 待填写 | 待执行 |
| ChatAnthropicVertex | chatanthropicvertex | anthropic_vertex | 待填写 | 待执行 |
| ChatVertexAI | chatvertexai | google_vertex | 待填写 | 待执行 |
| ChatAnthropic | chatanthropic | anthropic_messages | 待填写 | 待执行 |
| ChatAnthropicTools | chatanthropictools | anthropic_messages | 待填写 | 待执行 |
| ChatGoogleGenerativeAI | chatgooglegenerativeai | google_genai | 待填写 | 待执行 |
| ChatBedrock | chatbedrock | bedrock_converse | 待填写 | 待执行 |
| ChatOllama | chatollama | ollama_chat | 待填写 | 待执行 |
| ChatDatabricks | chatdatabricks | openai_chat | 待填写 | 待执行 |
| ChatGroq | chatgroq | openai_chat | 待填写 | 待执行 |
| ChatHuggingFace | chathuggingface | openai_chat | 待填写 | 待执行 |
| ChatLiteLLM | chatlitellm | openai_chat | 待填写 | 待执行 |
| AzureAIChatCompletionsModel | azureaichatcompletionsmodel | openai_chat | 待填写 | 待执行 |
| ChatFireworks | chatfireworks | openai_chat | 待填写 | 待执行 |
| ChatMistralAI | chatmistralai | openai_chat | 待填写 | 待执行 |
| ChatOpenRouter | chatopenrouter | openai_chat | 待填写 | 待执行 |
| ChatCohere | chatcohere | cohere_chat | 待填写 | 待执行 |
| ChatXAI | chatxai | openai_chat | 待填写 | 待执行 |
| ChatNVIDIA | chatnvidia | openai_chat | 待填写 | 待执行 |
| ChatDeepSeek | chatdeepseek | openai_chat | 2026-10-18，Windows x64，api.deepseek.com，deepseek-v4-flash；SDK 1.1.1，默认／high 强度；[完整范围与 SDK 引用](../../implementation/core-service/provider-capability-compatibility.md#真实服务与启动验收) | 部分通过：文本、工具续轮、JSON 与本地 Schema；其他验收项待执行 |
| ChatWatsonx | chatwatsonx | watsonx_chat | 待填写 | 待执行 |
| ChatPerplexity | chatperplexity | openai_chat, openai_responses | 待填写 | 待执行 |
| ChatCerebras | chatcerebras | openai_chat | 待填写 | 待执行 |
| ChatBaseten | chatbaseten | openai_chat | 待填写 | 待执行 |
| ChatOCIGenerativeAI | chatocigenerativeai | oci_chat | 待填写 | 待执行 |
| ChatOCIModelDeployment | chatocimodeldeployment | oci_deployment | 待填写 | 待执行 |
| ChatTogether | chattogether | openai_chat | 待填写 | 待执行 |
| ChatSambaNova | chatsambanova | openai_chat | 待填写 | 待执行 |
| ChatQwen | chatqwen | openai_chat | 待填写 | 待执行 |
| ChatQwQ | chatqwq | openai_chat | 待填写 | 待执行 |
| ChatUpstage | chatupstage | openai_chat | 待填写 | 待执行 |
| ChatMoonshot | chatmoonshot | openai_chat | 待填写 | 待执行 |
| ChatClovaX | chatclovax | openai_chat | 待填写 | 待执行 |
| ChatAI21 | chatai21 | openai_chat | 待填写 | 待执行 |
| ChatParallel | chatparallel | openai_chat | 待填写 | 待执行 |
| ChatCloudflareWorkersAI | chatcloudflareworkersai | openai_chat | 待填写 | 待执行 |
| ChatNebius | chatnebius | openai_chat | 待填写 | 待执行 |
| ChatAmazonNova | chatamazonnova | openai_chat | 待填写 | 待执行 |
| ChatGradient | chatgradient | openai_chat | 待填写 | 待执行 |
| ChatAimlapi | chataimlapi | openai_chat | 待填写 | 待执行 |
| ChatWriter | chatwriter | openai_chat | 待填写 | 待执行 |
| Apertis | apertis | openai_chat | 待填写 | 待执行 |
| ChatHubris | chathubris | openai_chat | 待填写 | 待执行 |
| ChatInterfaze | chatinterfaze | openai_chat | 待填写 | 待执行 |
| ChatContextual | chatcontextual | contextual_generate | 待填写 | 待执行 |
| ChatCrusoe | chatcrusoe | openai_chat | 待填写 | 待执行 |
| ChatOpenZoo | chatopenzoo | openai_chat | 待填写 | 待执行 |
| ChatPredictionGuard | chatpredictionguard | openai_chat | 待填写 | 待执行 |
| ChatBrainiall | chatbrainiall | openai_chat | 待填写 | 待执行 |
| ChatXinference | chatxinference | openai_chat | 待填写 | 待执行 |
| ChatKinetica | chatkinetica | kinetica_sql | 待填写 | 待执行 |
| ChatRunPod | chatrunpod | runpod_jobs | 待填写 | 待执行 |
| ChatSarvam | chatsarvam | openai_chat | 待填写 | 待执行 |
| ChatKServe | chatkserve | openai_chat | 待填写 | 待执行 |
| ChatFeatherlessAI | chatfeatherlessai | openai_chat | 待填写 | 待执行 |
| ChatAbso | chatabso | openai_chat | 待填写 | 待执行 |
| ChatDiffbot | chatdiffbot | openai_chat | 待填写 | 待执行 |
| ChatYutoriNavigator | chatyutorinavigator | openai_chat | 待填写 | 待执行 |
| ChatDoubleword | chatdoubleword | openai_chat | 待填写 | 待执行 |
| ModelScopeChatEndpoint | modelscopechatendpoint | openai_chat | 待填写 | 待执行 |
| ChatAppleFoundationModels | chatapplefoundationmodels | apple_foundation | 待填写 | 待执行 |
| SpendGuardChatModel | spendguardchatmodel | spendguard | 待填写 | 待执行 |
| ChatAlephantAI | chatalephantai | openai_chat | 待填写 | 待执行 |
| ChatPipeshift | chatpipeshift | openai_chat | 待填写 | 待执行 |
| ChatDuel | chatduel | openai_chat | 待填写 | 待执行 |
| ChatNetmind | chatnetmind | openai_chat | 待填写 | 待执行 |
| ChatNeuralwatt | chatneuralwatt | openai_chat | 待填写 | 待执行 |
| ChatSeekrFlow | chatseekrflow | openai_chat | 待填写 | 待执行 |
| ChatThalam | chatthalam | openai_chat | 待填写 | 待执行 |
| ChatGreenNode | chatgreennode | openai_chat | 待填写 | 待执行 |
| ChatEmpirioLabs | chatempiriolabs | openai_chat | 待填写 | 待执行 |
| ChatKalibr | chatkalibr | kalibr_router | 待填写 | 待执行 |
| ChatTelnyx | chattelnyx | openai_chat | 待填写 | 待执行 |
| 1Claw | 1claw | openai_chat | 待填写 | 待执行 |
| Auxen | auxen | openai_chat | 待填写 | 待执行 |
| DaoXE | daoxe | openai_chat | 待填写 | 待执行 |
| FuturMix | futurmix | openai_chat | 待填写 | 待执行 |
| Snowflake Cortex REST API | snowflake-cortex-rest-api | openai_chat | 待填写 | 待执行 |
| Synthorai | synthorai | openai_chat, anthropic_messages | 待填写 | 待执行 |
| TokenMix | tokenmix | openai_chat | 待填写 | 待执行 |
| Tuning Engines | tuning-engines | openai_chat | 待填写 | 待执行 |
