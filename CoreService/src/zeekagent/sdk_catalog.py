"""Audited worker adapters shared with isolated environments without importing their SDKs."""

from types import MappingProxyType

# Package, public import path, and default wire protocol. This is not the full UI catalog.
SDK_ADAPTERS = MappingProxyType(
    {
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
    }
)

# Adapters using pinned internal construction hooks cannot accept arbitrary SDK versions.
SDK_PINNED_VERSIONS = MappingProxyType({"chatnvidia": "1.4.3"})
