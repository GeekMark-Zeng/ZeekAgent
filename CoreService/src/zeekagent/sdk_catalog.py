"""Audited worker adapters shared with isolated environments without importing their SDKs."""

from types import MappingProxyType

# Package, public import path, and native wire protocol. This is not the full UI catalog.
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
    }
)
