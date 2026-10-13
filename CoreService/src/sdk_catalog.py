"""Audited worker adapters shared with isolated environments without importing their SDKs."""

from types import MappingProxyType

# Package, public import path, and default wire protocol. This is not the full UI catalog.
SDK_ADAPTERS = MappingProxyType(
    {
        "chatabso": ("langchain-abso", "langchain_abso.ChatAbso", "openai_chat"),
        "chatwatsonx": ("langchain-ibm", "langchain_ibm.ChatWatsonx", "watsonx_chat"),
        "chatkalibr": ("langchain-kalibr", "langchain_kalibr.ChatKalibr", "kalibr_router"),
        "spendguardchatmodel": (
            "spendguard-sdk",
            "spendguard.integrations.langchain.SpendGuardChatModel",
            "spendguard",
        ),
        "chatapplefoundationmodels": (
            "langchain-apple-foundation-models",
            "langchain_apple_foundation_models.ChatAppleFoundationModels",
            "apple_foundation",
        ),
        "chatocigenerativeai": ("langchain-oci", "langchain_oci.ChatOCIGenAI", "oci_chat"),
        "chatocimodeldeployment": (
            "langchain-oci",
            "langchain_oci.ChatOCIModelDeployment",
            "oci_deployment",
        ),
        "chatbedrock": ("langchain-aws", "langchain_aws.ChatBedrock", "bedrock_converse"),
        "chatvertexai": (
            "langchain-google-vertexai",
            "langchain_google_vertexai.ChatVertexAI",
            "google_vertex",
        ),
        "chatanthropicvertex": (
            "langchain-google-vertexai",
            "langchain_google_vertexai.model_garden.ChatAnthropicVertex",
            "anthropic_vertex",
        ),
        "chatkinetica": ("langchain-kinetica", "langchain_kinetica.ChatKinetica", "kinetica_sql"),
        "chatrunpod": ("langchain-runpod", "langchain_runpod.ChatRunPod", "runpod_jobs"),
        "chatcontextual": (
            "langchain-contextual",
            "langchain_contextual.ChatContextual",
            "contextual_generate",
        ),
        "chatdeepseek": ("langchain-deepseek", "langchain_deepseek.ChatDeepSeek", "openai_chat"),
        "chatgroq": ("langchain-groq", "langchain_groq.ChatGroq", "openai_chat"),
        "chatopenrouter": (
            "langchain-openrouter",
            "langchain_openrouter.ChatOpenRouter",
            "openai_chat",
        ),
        "chatqwen": ("langchain-qwq", "langchain_qwq.ChatQwen", "openai_chat"),
        "chatqwq": ("langchain-qwq", "langchain_qwq.ChatQwQ", "openai_chat"),
        "chatmoonshot": ("langchain-moonshot", "langchain_moonshot.ChatMoonshot", "openai_chat"),
        "chatgooglegenerativeai": (
            "langchain-google-genai",
            "langchain_google_genai.ChatGoogleGenerativeAI",
            "google_genai",
        ),
        "chatollama": ("langchain-ollama", "langchain_ollama.ChatOllama", "ollama_chat"),
        "chatfireworks": (
            "langchain-fireworks",
            "langchain_fireworks.ChatFireworks",
            "openai_chat",
        ),
        "chattogether": ("langchain-together", "langchain_together.ChatTogether", "openai_chat"),
        "chatxai": ("langchain-xai", "langchain_xai.ChatXAI", "openai_chat"),
        "chatperplexity": (
            "langchain-perplexity",
            "langchain_perplexity.ChatPerplexity",
            "openai_chat",
        ),
        "chatcerebras": ("langchain-cerebras", "langchain_cerebras.ChatCerebras", "openai_chat"),
        "chatnebius": ("langchain-nebius", "langchain_nebius.ChatNebius", "openai_chat"),
        "chatsambanova": (
            "langchain-sambanova",
            "langchain_sambanova.ChatSambaNova",
            "openai_chat",
        ),
        "chatupstage": ("langchain-upstage", "langchain_upstage.ChatUpstage", "openai_chat"),
        "chatmistralai": (
            "langchain-mistralai",
            "langchain_mistralai.ChatMistralAI",
            "openai_chat",
        ),
        "chatbaseten": ("langchain-baseten", "langchain_baseten.ChatBaseten", "openai_chat"),
        "chatclovax": ("langchain-naver", "langchain_naver.ChatClovaX", "openai_chat"),
        "chatnvidia": (
            "langchain-nvidia-ai-endpoints",
            "langchain_nvidia_ai_endpoints.ChatNVIDIA",
            "openai_chat",
        ),
        "chataimlapi": ("langchain-aimlapi", "langchain_aimlapi.ChatAimlapi", "openai_chat"),
        "chatcrusoe": ("langchain-crusoe", "langchain_crusoe.ChatCrusoe", "openai_chat"),
        "chatfeatherlessai": (
            "langchain-featherless-ai",
            "langchain_featherless_ai.ChatFeatherlessAi",
            "openai_chat",
        ),
        "chatdoubleword": (
            "langchain-doubleword",
            "langchain_doubleword.ChatDoubleword",
            "openai_chat",
        ),
        "chathubris": ("langchain-hubris", "langchain_hubris.ChatHubris", "openai_chat"),
        "chatopenzoo": ("langchain-openzoo", "langchain_openzoo.ChatOpenZoo", "openai_chat"),
        "chatbrainiall": (
            "langchain-brainiall",
            "langchain_brainiall.ChatBrainiall",
            "openai_chat",
        ),
        "chatduel": ("langchain-duel", "langchain_duel.ChatDuel", "openai_chat"),
        "chatnetmind": ("langchain-netmind", "langchain_netmind.ChatNetmind", "openai_chat"),
        "chatneuralwatt": (
            "langchain-neuralwatt",
            "langchain_neuralwatt.ChatNeuralwatt",
            "openai_chat",
        ),
        "chatthalam": ("langchain-thalam", "langchain_thalam.ChatThalam", "openai_chat"),
        "chatgreennode": (
            "langchain-greennode",
            "langchain_greennode.ChatGreenNode",
            "openai_chat",
        ),
        "chatempiriolabs": (
            "langchain-empiriolabs",
            "langchain_empiriolabs.ChatEmpirioLabs",
            "openai_chat",
        ),
        "chattelnyx": ("langchain-telnyx", "langchain_telnyx.ChatTelnyx", "openai_chat"),
        "apertis": ("langchain-apertis", "langchain_apertis.ChatApertis", "openai_chat"),
        "chatamazonnova": (
            "langchain-amazon-nova",
            "langchain_amazon_nova.ChatAmazonNova",
            "openai_chat",
        ),
        "chatsarvam": ("langchain-sarvamcloud", "langchain_sarvamcloud.ChatSarvam", "openai_chat"),
        "modelscopechatendpoint": (
            "langchain-modelscope-integration",
            "langchain_modelscope.ModelScopeChatEndpoint",
            "openai_chat",
        ),
        "chatinterfaze": (
            "interfaze-langchain",
            "interfaze_langchain.ChatInterfaze",
            "openai_chat",
        ),
        "chatyutorinavigator": (
            "langchain-yutori",
            "langchain_yutori.ChatYutoriNavigator",
            "openai_chat",
        ),
        "chatwriter": ("langchain-writer", "langchain_writer.ChatWriter", "openai_chat"),
        "chathuggingface": (
            "langchain-huggingface",
            "langchain_huggingface.ChatHuggingFace",
            "openai_chat",
        ),
        "chatlitellm": ("langchain-litellm", "langchain_litellm.ChatLiteLLM", "openai_chat"),
        "chatpipeshift": (
            "langchain-pipeshift",
            "langchain_pipeshift.ChatPipeshift",
            "openai_chat",
        ),
        "chatai21": ("langchain-ai21", "langchain_ai21.ChatAI21", "openai_chat"),
        "chatcloudflareworkersai": (
            "langchain-cloudflare",
            "langchain_cloudflare.chat_models.ChatCloudflareWorkersAI",
            "openai_chat",
        ),
        "chatgradient": ("langchain-gradient", "langchain_gradient.ChatGradient", "openai_chat"),
        "chatalephantai": (
            "langchain-alephantai",
            "langchain_alephantai.ChatAlephantAI",
            "openai_chat",
        ),
        "chatcohere": ("langchain-cohere", "langchain_cohere.ChatCohere", "cohere_chat"),
        "chatparallel": ("langchain-parallel", "langchain_parallel.ChatParallel", "openai_chat"),
        "chatxinference": (
            "langchain-xinference",
            "langchain_xinference.chat_models.ChatXinference",
            "openai_chat",
        ),
        "chatkserve": ("langchain-kserve", "langchain_kserve.ChatKServe", "openai_chat"),
        "chatdiffbot": ("langchain-diffbot", "langchain_diffbot.ChatDiffbot", "openai_chat"),
        "chatdatabricks": (
            "databricks-langchain",
            "databricks_langchain.ChatDatabricks",
            "openai_chat",
        ),
        "azureaichatcompletionsmodel": (
            "langchain-azure-ai",
            "langchain_azure_ai.chat_models.AzureAIChatCompletionsModel",
            "openai_chat",
        ),
        "chatseekrflow": (
            "langchain-seekrflow",
            "langchain_seekrflow.ChatSeekrFlow",
            "openai_chat",
        ),
        "chatpredictionguard": (
            "langchain-predictionguard",
            "langchain_predictionguard.ChatPredictionGuard",
            "openai_chat",
        ),
    }
)

# Adapters using pinned internal construction hooks cannot accept arbitrary SDK versions.
SDK_PINNED_VERSIONS = MappingProxyType(
    {
        "chatabso": "0.1.3",
        "chatwatsonx": "1.1.0",
        "chatkalibr": "0.1.0",
        "spendguardchatmodel": "0.6.1",
        "chatapplefoundationmodels": "0.2.0",
        "chatocigenerativeai": "0.3.2",
        "chatocimodeldeployment": "0.3.2",
        "chatbedrock": "1.7.6",
        "chatvertexai": "3.2.4",
        "chatanthropicvertex": "3.2.4",
        "chatkinetica": "1.3.0",
        "chatrunpod": "0.2.0",
        "chatcontextual": "0.4.5",
        "chatnvidia": "1.4.3",
        "apertis": "0.2.0",
        "chatsarvam": "0.1.2",
        "modelscopechatendpoint": "0.1.1",
        "chatwriter": "0.3.5",
        "chathuggingface": "1.2.2",
        "chatlitellm": "0.7.1",
        "chatcohere": "0.6.0",
        "chatgradient": "1.0.0",
        "chatcloudflareworkersai": "0.3.9",
        "chatai21": "1.2.0",
        "chatpipeshift": "0.1.1",
        "chatparallel": "0.5.0",
        "chatkserve": "0.2.3",
        "chatpredictionguard": "0.3.0",
        "chatxinference": "0.1.2",
        "chatdiffbot": "0.1.1",
        "chatseekrflow": "0.1.0",
        "azureaichatcompletionsmodel": "1.2.10",
        "chatdatabricks": "0.20.0",
    }
)
SDK_PINNED_DEPENDENCIES = MappingProxyType(
    {
        "chatabso": MappingProxyType({"langchain-openai": "0.2.14"}),
        "chatwatsonx": MappingProxyType({"ibm-watsonx-ai": "1.7.2", "langchain-openai": "1.6.2"}),
        "chatkalibr": MappingProxyType({"kalibr": "1.14.4", "langchain-core": "1.6.3"}),
        "spendguardchatmodel": MappingProxyType({"langchain-core": "1.6.3", "protobuf": "5.29.6"}),
        "chatapplefoundationmodels": MappingProxyType(
            {"apple-foundation-models": "0.2.2", "langchain-core": "1.6.3"}
        ),
        "chatocigenerativeai": MappingProxyType(
            {"oci": "2.186.0", "langchain-openai": "1.6.2", "httpx-sse": "0.4.3"}
        ),
        "chatocimodeldeployment": MappingProxyType(
            {"oci": "2.186.0", "langchain-openai": "1.6.2", "httpx-sse": "0.4.3"}
        ),
        "chatbedrock": MappingProxyType(
            {"boto3": "1.43.94", "botocore": "1.43.94", "langchain-core": "1.6.3"}
        ),
        "chatvertexai": MappingProxyType(
            {
                "google-cloud-aiplatform": "1.165.1",
                "httpx-sse": "0.4.3",
                "langchain-core": "1.6.3",
                "google-auth": "2.58.0",
            }
        ),
        "chatanthropicvertex": MappingProxyType(
            {"anthropic": "0.125.0", "langchain-core": "1.6.3", "google-auth": "2.58.0"}
        ),
        "chatkinetica": MappingProxyType({"gpudb": "7.2.3.12", "langchain-openai": "1.6.2"}),
        "chatrunpod": MappingProxyType({"langchain-openai": "0.2.14"}),
        "chatcontextual": MappingProxyType(
            {"contextual-client": "0.4.0", "langchain-openai": "0.2.14"}
        ),
        "chatdatabricks": MappingProxyType(
            {"langchain-openai": "1.6.2", "openai": "3.14.0", "databricks-sdk": "0.139.0"}
        ),
        "azureaichatcompletionsmodel": MappingProxyType(
            {
                "openai": "3.14.0",
                "azure-core": "1.41.0",
                "langchain-openai": "1.6.2",
                "azure-identity": "1.25.3",
            }
        ),
        "apertis": MappingProxyType({"apertis": "0.3.0"}),
        "chatsarvam": MappingProxyType({"sarvamai": "0.1.33"}),
        "modelscopechatendpoint": MappingProxyType(
            {"langchain-community": "0.3.31", "langchain-openai": "0.2.14", "openai": "1.109.1"}
        ),
        "chatwriter": MappingProxyType({"writer-sdk": "2.3.0"}),
        "chathuggingface": MappingProxyType({"huggingface-hub": "1.31.0"}),
        "chatlitellm": MappingProxyType({"litellm": "1.100.1", "openai": "2.54.0"}),
        "chatpipeshift": MappingProxyType({"openai": "1.109.1", "langchain-openai": "0.2.14"}),
        "chatai21": MappingProxyType({"ai21": "3.3.0", "langchain-openai": "0.2.14"}),
        "chatcloudflareworkersai": MappingProxyType({"langchain-openai": "1.6.2"}),
        "chatgradient": MappingProxyType(
            {"pydo": "0.39.0", "azure-core": "1.41.0", "langchain-openai": "1.6.2"}
        ),
        "chatcohere": MappingProxyType({"cohere": "5.21.1"}),
        "chatparallel": MappingProxyType({"langchain-openai": "1.0.0", "openai": "1.109.1"}),
        "chatkserve": MappingProxyType({"langchain-openai": "1.6.2"}),
        "chatpredictionguard": MappingProxyType(
            {"predictionguard": "2.11.2", "langchain-openai": "0.2.14", "openai": "1.109.1"}
        ),
        "chatxinference": MappingProxyType(
            {"xinference-client": "1.16.0", "langchain-openai": "0.2.14"}
        ),
        "chatdiffbot": MappingProxyType({"diffbot-python": "0.2.3", "langchain-openai": "1.6.2"}),
        "chatseekrflow": MappingProxyType({"seekrai": "0.4.4", "langchain-openai": "0.2.14"}),
    }
)
