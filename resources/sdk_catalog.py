"""Audited worker adapters shared with isolated environments without importing their SDKs."""

import json
from collections.abc import Collection, Mapping
from functools import cache
from pathlib import Path
from types import MappingProxyType

_HOST_ADAPTERS = {
    "openai": ("langchain-openai", "langchain_openai.ChatOpenAI", "openai_chat"),
    "azure": ("langchain-openai", "langchain_openai.AzureChatOpenAI", "openai_chat"),
    "anthropic": (
        "langchain-anthropic",
        "langchain_anthropic.ChatAnthropic",
        "anthropic_messages",
    ),
}

# Only explicitly listed integrations may use the host instead of an isolated runtime.
CORE_SDK_ADAPTERS = MappingProxyType(
    {
        name: _HOST_ADAPTERS[route]
        for name, route in json.loads(
            (Path(__file__).parent / "providers/core-sdk-routes.json").read_text(encoding="utf-8")
        ).items()
    }
)

# Package, public import path, and default wire protocol. This is not the full UI catalog.
SDK_ADAPTERS = MappingProxyType(
    {
        **CORE_SDK_ADAPTERS,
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
        "chatqwen": _HOST_ADAPTERS["openai"],
        "chatqwq": _HOST_ADAPTERS["openai"],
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


# These locks contain langchain-openai too. Their original root takes precedence.
_RECOVERY_ADAPTERS = {
    "chatqwen": ("langchain-qwq", "langchain_qwq.ChatQwen", "openai_chat"),
    "chatqwq": ("langchain-qwq", "langchain_qwq.ChatQwQ", "openai_chat"),
}


def locked_adapter(identifier: str, packages: Collection[str]) -> tuple[str, str, str]:
    """Select only catalogued imports, never an import path supplied by a manifest."""
    previous = _RECOVERY_ADAPTERS.get(identifier)
    if previous is not None and previous[0] in packages:
        return previous
    current = SDK_ADAPTERS.get(identifier)
    if current is None or current[0] not in packages:
        raise ValueError("SDK plans require unique packages and the selected integration package.")
    return current


@cache
def reviewed_version_sets(identifier: str) -> tuple[Mapping[str, str], ...]:
    """Retain reviewed dependency checks for already frozen SDK environments."""
    if identifier not in SDK_PINNED_VERSIONS:
        return ()
    current = {
        SDK_ADAPTERS[identifier][0]: SDK_PINNED_VERSIONS[identifier],
        **SDK_PINNED_DEPENDENCIES.get(identifier, {}),
    }
    recovery = json.loads(
        (Path(__file__).parent / "providers/sdk-recovery-versions.json").read_text(encoding="utf-8")
    ).get(identifier)
    values = [current]
    if recovery is not None and recovery != current:
        values.append(recovery)
    return tuple(MappingProxyType(value) for value in values)


# Construction hooks accept only the current or explicitly preserved reviewed dependency sets.
SDK_PINNED_VERSIONS = MappingProxyType(
    {
        "chatabso": "0.1.3",
        "chatwatsonx": "1.1.2",
        "chatkalibr": "0.1.0",
        "spendguardchatmodel": "0.6.1",
        "chatapplefoundationmodels": "0.2.0",
        "chatocigenerativeai": "0.3.2",
        "chatocimodeldeployment": "0.3.2",
        "chatbedrock": "1.9.0",
        "chatvertexai": "3.2.4",
        "chatanthropicvertex": "3.2.4",
        "chatkinetica": "1.3.0",
        "chatrunpod": "0.2.0",
        "chatcontextual": "0.4.5",
        "chatnvidia": "1.5.0",
        "apertis": "0.2.0",
        "chatsarvam": "0.1.2",
        "modelscopechatendpoint": "0.1.1",
        "chatwriter": "0.3.5",
        "chathuggingface": "1.2.3",
        "chatlitellm": "0.11.1",
        "chatcohere": "0.6.0",
        "chatgradient": "1.0.0",
        "chatcloudflareworkersai": "0.4.2",
        "chatai21": "1.2.0",
        "chatpipeshift": "0.1.1",
        "chatparallel": "0.5.0",
        "chatkserve": "0.2.3",
        "chatpredictionguard": "0.4.0",
        "chatxinference": "0.1.2",
        "chatdiffbot": "0.2.0",
        "chatseekrflow": "0.1.0",
        "azureaichatcompletionsmodel": "1.2.10",
        "chatdatabricks": "0.21.0",
    }
)
SDK_PINNED_DEPENDENCIES = MappingProxyType(
    {
        "chatabso": {"langchain-openai": "0.3.35"},
        "chatwatsonx": {"ibm-watsonx-ai": "1.8.0", "langchain-openai": "1.7.2"},
        "chatkalibr": {"kalibr": "1.14.4", "langchain-core": "1.6.12"},
        "spendguardchatmodel": {"langchain-core": "1.6.12", "protobuf": "5.29.6"},
        "chatapplefoundationmodels": {
            "apple-foundation-models": "0.2.2",
            "langchain-core": "1.6.12",
        },
        "chatocigenerativeai": {
            "oci": "2.188.0",
            "langchain-openai": "1.7.2",
            "httpx-sse": "0.4.3",
        },
        "chatocimodeldeployment": {
            "oci": "2.188.0",
            "langchain-openai": "1.7.2",
            "httpx-sse": "0.4.3",
        },
        "chatbedrock": {"boto3": "1.43.114", "botocore": "1.43.114", "langchain-core": "1.6.12"},
        "chatvertexai": {
            "google-cloud-aiplatform": "1.165.1",
            "httpx-sse": "0.4.3",
            "langchain-core": "1.6.12",
            "google-auth": "2.62.0",
        },
        "chatanthropicvertex": {
            "anthropic": "1.15.0",
            "langchain-core": "1.6.12",
            "google-auth": "2.62.0",
        },
        "chatkinetica": {"gpudb": "7.2.3.13", "langchain-openai": "1.7.2"},
        "chatrunpod": {"langchain-openai": "0.3.35"},
        "chatcontextual": {"contextual-client": "0.4.0", "langchain-openai": "0.3.35"},
        "chatdatabricks": {
            "langchain-openai": "1.7.2",
            "openai": "3.35.1",
            "databricks-sdk": "0.153.0",
        },
        "azureaichatcompletionsmodel": {
            "openai": "3.35.1",
            "azure-core": "1.41.0",
            "langchain-openai": "1.7.2",
            "azure-identity": "1.26.0",
        },
        "apertis": {"apertis": "0.3.0"},
        "chatsarvam": {"sarvamai": "0.1.37"},
        "modelscopechatendpoint": {
            "langchain-community": "0.3.31",
            "langchain-openai": "0.2.14",
            "openai": "1.109.1",
        },
        "chatwriter": {"writer-sdk": "2.4.0"},
        "chathuggingface": {"huggingface-hub": "1.33.0"},
        "chatlitellm": {"litellm": "1.105.1", "openai": "2.54.0"},
        "chatpipeshift": {"openai": "1.109.1", "langchain-openai": "0.2.14"},
        "chatai21": {"ai21": "3.3.0", "langchain-openai": "0.3.35"},
        "chatcloudflareworkersai": {"langchain-openai": "1.7.2"},
        "chatgradient": {"pydo": "0.39.0", "azure-core": "1.41.0", "langchain-openai": "1.7.2"},
        "chatcohere": {"cohere": "5.21.1"},
        "chatparallel": {"langchain-openai": "1.1.9", "openai": "1.109.1"},
        "chatkserve": {"langchain-openai": "1.7.2"},
        "chatpredictionguard": {
            "predictionguard": "2.12.0",
            "langchain-openai": "1.7.2",
            "openai": "3.35.1",
        },
        "chatxinference": {"xinference-client": "1.16.0", "langchain-openai": "0.3.35"},
        "chatdiffbot": {"diffbot-python": "0.3.0", "langchain-openai": "1.7.2"},
        "chatseekrflow": {"seekrai": "0.4.4", "langchain-openai": "0.3.35"},
    }
)
