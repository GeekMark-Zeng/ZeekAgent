"""Construct audited native SDK clients inside their own dependency environment."""

import importlib
import os
import sys
from contextlib import asynccontextmanager
from math import ceil
from pathlib import Path
from typing import Any

# Workers run as isolated scripts; this module must not import the core package dependencies.
if __package__:
    from zeekagent import sdk_catalog
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[5]))
    sdk_catalog = importlib.import_module("sdk_catalog")

CORE_SDK_ADAPTERS = sdk_catalog.CORE_SDK_ADAPTERS

content_adapters = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_content"
    if __package__
    else "sdk_worker_content"
)

OPENAI_RESOURCE_ADAPTERS = frozenset(
    {
        "chatnebius",
        "chatcrusoe",
        "chataimlapi",
        "chatfeatherlessai",
        "chatnetmind",
        "chatgreennode",
        "chatempiriolabs",
        "chattelnyx",
        "modelscopechatendpoint",
        "azureaichatcompletionsmodel",
    }
)


def native_class(integration_id: str) -> Any:
    if integration_id == "chatkalibr":
        from types import ModuleType

        os.environ["KALIBR_AUTO_INSTRUMENT"] = "false"
        disabled = ModuleType("kalibr.agents_sync")
        disabled.__dict__["sync_agents_md_background"] = lambda: None
        sys.modules["kalibr.agents_sync"] = disabled
    if integration_id == "chatlitellm":
        os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
        sdk: Any = importlib.import_module("litellm")
        sdk.telemetry = False
        sdk.turn_off_message_logging = True
        sdk.disable_streaming_logging = True
        sdk.disable_token_counter = True
        sdk.route_all_chat_openai_to_responses = False
        sdk.drop_params = False
        sdk.disable_hf_tokenizer_download = True
    if integration_id == "modelscopechatendpoint":
        imports = importlib.import_module(
            "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_imports"
            if __package__
            else "sdk_worker_imports"
        )
        return imports.modelscope_chat_class()
    root = os.environ.get("ZEEK_SDK_ROOT", sdk_catalog.SDK_ADAPTERS[integration_id][0])
    module, name = sdk_catalog.locked_adapter(integration_id, (root,))[1].rsplit(".", 1)
    model = getattr(importlib.import_module(module), name)
    if integration_id == "chatdeepseek":
        adapter = importlib.import_module(
            "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_deepseek"
            if __package__
            else "sdk_worker_deepseek"
        )
        return adapter.managed_deepseek_class(model)
    return model


def http_module_for(integration_id: str) -> Any:
    if integration_id in CORE_SDK_ADAPTERS and integration_id not in {
        "chatanthropic",
        "chatanthropictools",
    }:
        native = importlib.import_module("openai").AsyncOpenAI
        annotation = native.__init__.__annotations__.get("http_client", "")
        return importlib.import_module("httpx2" if "httpx2" in str(annotation) else "httpx")
    if integration_id in {"chatanthropicvertex", "chatanthropic", "chatanthropictools"}:
        sdk = importlib.import_module("anthropic")
        native = (
            sdk.AsyncAnthropicVertex
            if integration_id == "chatanthropicvertex"
            else sdk.AsyncAnthropic
        )
        annotation = native.__init__.__annotations__.get("http_client", "")
        return importlib.import_module("httpx2" if "httpx2" in str(annotation) else "httpx")
    model = native_class(integration_id)
    field = model.model_fields.get("http_async_client")
    return importlib.import_module(
        "httpx2" if field is not None and "httpx2" in str(field.annotation) else "httpx"
    )


@asynccontextmanager
async def native_model(
    integration_id: str, parameters: dict[str, Any], broker: Any, reject: Any, channel: Any = None
) -> Any:
    if integration_id in CORE_SDK_ADAPTERS:
        adapter = importlib.import_module(
            "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_core"
            if __package__
            else "sdk_worker_core"
        )
        async with adapter.core_model(parameters, broker, reject) as model:
            yield model
        return
    http = http_module_for(integration_id)
    parameters = dict(parameters)
    window = parameters.pop("context_window_tokens")
    timeout = parameters.pop("timeout")
    common = {"cache": False, "output_version": "v1"}
    model_class = native_class(integration_id)
    core_fields = importlib.import_module(
        "langchain_core.language_models"
    ).BaseChatModel.model_fields
    if "output_version" not in core_fields:
        common.pop("output_version")
    if "profile" not in core_fields:
        parameters.pop("profile", None)
    if integration_id == "azureaichatcompletionsmodel":
        adapter = importlib.import_module(
            "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_azure_ai"
            if __package__
            else "sdk_worker_azure_ai"
        )
        model_class = adapter.azure_ai_class(model_class)
    if integration_id in {
        "chattogether",
        "chatcerebras",
        "chatnebius",
        "chatupstage",
        "chatclovax",
        "chataimlapi",
        "chatcrusoe",
        "chatdoubleword",
        "chathubris",
        "chatopenzoo",
        "chatbrainiall",
        "chatduel",
        "chatneuralwatt",
        "chatthalam",
        "chatgreennode",
        "chattelnyx",
        "chatempiriolabs",
        "chatyutorinavigator",
        "chatalephantai",
    }:
        model_class = content_adapters.openai_delta_reasoning(model_class)
    elif integration_id in {"chatfireworks", "modelscopechatendpoint"}:
        model_class = content_adapters.fireworks_with_reasoning(model_class)
    async with http.AsyncClient(transport=broker, trust_env=False) as async_http:
        with http.Client(transport=reject, trust_env=False) as sync_http:
            if integration_id in {"chatkalibr", "spendguardchatmodel"}:
                guard_clients = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
                    if __package__
                    else "sdk_worker_clients"
                )
                guard_clients.verify_client_versions(integration_id)
                if channel is None:
                    raise ValueError("Wrapper execution requires an owned channel.")
                if integration_id == "chatkalibr":
                    wrapper = importlib.import_module(
                        "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_kalibr"
                        if __package__
                        else "sdk_worker_kalibr"
                    )
                    yield wrapper.kalibr_model(model_class, parameters, common, sync_http, channel)
                else:
                    wrapper = importlib.import_module(
                        "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_spendguard"
                        if __package__
                        else "sdk_worker_spendguard"
                    )
                    async with wrapper.spendguard_model(
                        model_class, parameters, common, channel
                    ) as model:
                        yield model
                return
            if integration_id in {"chatocigenerativeai", "chatocimodeldeployment"}:
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_oci"
                    if __package__
                    else "sdk_worker_oci"
                )
                async with adapter.oci_model(
                    integration_id, model_class, parameters, common, async_http
                ) as model:
                    yield model
                return
            if integration_id == "chatapplefoundationmodels":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_apple"
                    if __package__
                    else "sdk_worker_apple"
                )
                identity_clients = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
                    if __package__
                    else "sdk_worker_clients"
                )
                identity_clients.verify_client_versions(integration_id)
                afm = importlib.import_module("applefoundationmodels")
                yield adapter.apple_model(model_class, parameters, common, afm.Session)
                return
            if integration_id == "chatwatsonx":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_watsonx"
                    if __package__
                    else "sdk_worker_watsonx"
                )
                async with adapter.watsonx_model(
                    model_class, parameters, common, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatbedrock":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_bedrock"
                    if __package__
                    else "sdk_worker_bedrock"
                )
                async with adapter.bedrock_model(
                    model_class, parameters, common, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id in {"chatvertexai", "chatanthropicvertex"}:
                module = (
                    "sdk_worker_vertex"
                    if integration_id == "chatvertexai"
                    else "sdk_worker_anthropic_vertex"
                )
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations." + module
                    if __package__
                    else module
                )
                async with adapter.vertex_model(
                    model_class, parameters, common, async_http, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatkinetica":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_kinetica"
                    if __package__
                    else "sdk_worker_kinetica"
                )
                async with adapter.kinetica_model(
                    model_class, parameters, common, async_http
                ) as model:
                    yield model
                return
            if integration_id == "chatrunpod":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_runpod"
                    if __package__
                    else "sdk_worker_runpod"
                )
                async with adapter.runpod_model(
                    model_class, parameters, common, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatcontextual":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_contextual"
                    if __package__
                    else "sdk_worker_contextual"
                )
                async with adapter.contextual_model(
                    model_class, parameters, common, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatabso":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_abso"
                    if __package__
                    else "sdk_worker_abso"
                )
                async with adapter.abso_model(model_class, parameters, common, async_http) as model:
                    yield model
                return
            if integration_id == "chatseekrflow":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_seekrflow"
                    if __package__
                    else "sdk_worker_seekrflow"
                )
                async with adapter.seekrflow_model(
                    model_class, parameters, common, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatxinference":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_xinference"
                    if __package__
                    else "sdk_worker_xinference"
                )
                async with adapter.xinference_model(
                    model_class, parameters, common, async_http
                ) as model:
                    yield model
                return
            if integration_id in {
                "chatparallel",
                "chatkserve",
                "chatpredictionguard",
                "chatdiffbot",
                "chatdatabricks",
            }:
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_chat_builders"
                    if __package__
                    else "sdk_worker_chat_builders"
                )
                async with adapter.chat_builder_model(
                    integration_id, model_class, parameters, common, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatgradient":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_gradient"
                    if __package__
                    else "sdk_worker_gradient"
                )
                with adapter.gradient_model(
                    model_class, parameters, common, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatcloudflareworkersai":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_cloudflare"
                    if __package__
                    else "sdk_worker_cloudflare"
                )
                with adapter.cloudflare_model(
                    model_class, parameters, common, async_http, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatpipeshift":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_pipeshift"
                    if __package__
                    else "sdk_worker_pipeshift"
                )
                with adapter.pipeshift_model(
                    model_class, parameters, common, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatai21":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_ai21"
                    if __package__
                    else "sdk_worker_ai21"
                )
                with adapter.ai21_model(
                    model_class, parameters, common, sync_http, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatcohere":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_cohere"
                    if __package__
                    else "sdk_worker_cohere"
                )
                async with adapter.cohere_model(
                    model_class, parameters, common, async_http, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatlitellm":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_litellm"
                    if __package__
                    else "sdk_worker_litellm"
                )
                async with adapter.litellm_model(
                    model_class, parameters, common, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chathuggingface":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_huggingface"
                    if __package__
                    else "sdk_worker_huggingface"
                )
                async with adapter.huggingface_model(
                    model_class, parameters, common, broker, reject, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatwriter":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_writer"
                    if __package__
                    else "sdk_worker_writer"
                )
                async with adapter.writer_model(
                    model_class, parameters, common, async_http, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id in {"apertis", "chatamazonnova", "chatsarvam"}:
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
                    if __package__
                    else "sdk_worker_clients"
                )
                async with adapter.native_clients_model(
                    integration_id, model_class, parameters, common, async_http, sync_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatnvidia":
                adapter = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_nvidia"
                    if __package__
                    else "sdk_worker_nvidia"
                )
                async with adapter.nvidia_model(
                    model_class, parameters, async_http, timeout
                ) as model:
                    yield model
                return
            if integration_id == "chatmistralai":
                # This native integration consumes HTTPX clients directly, including SSE.
                async_http.base_url = parameters["base_url"]
                sync_http.base_url = parameters["base_url"]
                async_http.timeout = http.Timeout(timeout)
                sync_http.timeout = http.Timeout(timeout)
                model = model_class(
                    **parameters,
                    **common,
                    api_key="zeek-managed-credential",
                    client=sync_http,
                    async_client=async_http,
                    max_retries=0,
                    timeout=ceil(timeout),
                )
                yield model
                return
            if integration_id == "chatgooglegenerativeai":
                # Google's public client_args apply to both clients and force HTTPX over aiohttp.
                class DualTransport(http.BaseTransport, http.AsyncBaseTransport):  # type: ignore[misc,name-defined]
                    def handle_request(self, request: Any) -> Any:
                        return reject.handle_request(request)

                    async def handle_async_request(self, request: Any) -> Any:
                        return await broker.handle_async_request(request)

                parameters["max_output_tokens"] = parameters.pop("max_tokens")
                model = model_class(
                    **parameters,
                    **common,
                    api_key="zeek-managed-credential",
                    vertexai=False,
                    api_version="v1beta",
                    client_args={"transport": DualTransport(), "trust_env": False},
                    max_retries=1,
                    timeout=timeout,
                )
                try:
                    yield model
                finally:
                    await model.aclose()
                return
            if integration_id in {"chatfireworks", "chatperplexity"} | OPENAI_RESOURCE_ADAPTERS:
                sdk_module, sdk_name = (
                    ("openai", "OpenAI")
                    if integration_id in OPENAI_RESOURCE_ADAPTERS
                    else {
                        "chatfireworks": ("fireworks", "Fireworks"),
                        "chatperplexity": ("perplexity", "Perplexity"),
                    }[integration_id]
                )
                sdk = importlib.import_module(sdk_module)
                client_parameters = {
                    "api_key": "zeek-managed-credential",
                    "base_url": parameters.pop("base_url"),
                    "max_retries": 0,
                    "timeout": timeout,
                }
                if integration_id == "chataimlapi":
                    client_parameters["default_headers"] = model_class.model_fields[
                        "default_headers"
                    ].get_default(call_default_factory=True)
                async with getattr(sdk, "Async" + sdk_name)(
                    **client_parameters, http_client=async_http
                ) as async_sdk:
                    with getattr(sdk, sdk_name)(
                        **client_parameters, http_client=sync_http
                    ) as sync_sdk:
                        if integration_id in OPENAI_RESOURCE_ADAPTERS:
                            # Supply controlled resources before native client construction.
                            # The inherited JSON Schema stream also needs the public roots.
                            parameters.update(
                                root_client=sync_sdk,
                                root_async_client=async_sdk,
                                use_responses_api=False,
                                stream_usage=True,
                                base_url=client_parameters["base_url"],
                            )
                            if integration_id == "chatcrusoe":
                                parameters["crusoe_api_base"] = client_parameters["base_url"]
                            elif integration_id == "azureaichatcompletionsmodel":
                                parameters.update(
                                    endpoint=client_parameters["base_url"],
                                    credential="zeek-managed-credential",
                                    project_endpoint=None,
                                    api_version=None,
                                )
                            elif integration_id == "modelscopechatendpoint":
                                parameters.pop("use_responses_api")
                                parameters["modelscope_sdk_token"] = "zeek-managed-credential"
                        model = model_class(
                            **parameters,
                            **common,
                            api_key="zeek-managed-credential",
                            client=sync_sdk.chat.completions
                            if integration_id != "chatperplexity"
                            else sync_sdk,
                            async_client=content_adapters.OpenAIReasoningClient(
                                async_sdk.chat.completions
                            )
                            if integration_id == "modelscopechatendpoint"
                            else content_adapters.FireworksReasoningClient(
                                async_sdk.chat.completions
                            )
                            if integration_id == "chatfireworks"
                            else async_sdk.chat.completions
                            if integration_id in OPENAI_RESOURCE_ADAPTERS
                            else async_sdk,
                            max_retries=0,
                            timeout=timeout,
                        )
                        yield model
                return
            if integration_id == "chatollama":
                parameters["num_predict"] = parameters.pop("max_tokens")
                if "reasoning_effort" in parameters:
                    parameters["reasoning"] = parameters.pop("reasoning_effort")
                model = model_class(
                    **parameters,
                    **common,
                    num_ctx=window,
                    validate_model_on_init=False,
                    client_kwargs={"trust_env": False, "timeout": timeout},
                    async_client_kwargs={"transport": broker},
                    sync_client_kwargs={"transport": reject},
                )
                # The transport is shared; the SDK's clients live only in this owned worker.
            elif integration_id == "chatopenrouter":
                sdk = importlib.import_module("openrouter")
                if "reasoning_effort" in parameters:
                    parameters["reasoning"] = {"effort": parameters.pop("reasoning_effort")}
                client = sdk.OpenRouter(
                    api_key="zeek-managed-credential",
                    server_url=parameters["base_url"],
                    client=sync_http,
                    async_client=async_http,
                    retry_config=None,
                    timeout_ms=int(timeout * 1000),
                )
                model = model_class(
                    **parameters,
                    **common,
                    api_key="zeek-managed-credential",
                    client=client,
                    max_retries=0,
                    timeout=int(timeout * 1000),
                )
            else:
                extra: dict[str, Any] = (
                    {"use_responses_api": False}
                    if integration_id not in {"chatgroq", "chatsambanova"}
                    else {}
                )
                if integration_id == "chatsambanova":
                    extra["stream_options"] = {"include_usage": True}
                elif integration_id in {"chatqwen", "chatqwq"}:
                    if os.environ.get("ZEEK_SDK_ROOT") == "langchain-openai":
                        model_class = content_adapters.dashscope_chat(model_class)
                        extra["stream_usage"] = True
                elif integration_id in {
                    "chatcerebras",
                    "chatupstage",
                    "chatbaseten",
                    "chatclovax",
                    "chathubris",
                    "chatopenzoo",
                    "chatbrainiall",
                    "chatduel",
                    "chatneuralwatt",
                    "chatthalam",
                    "chatyutorinavigator",
                    "chatalephantai",
                }:
                    extra["stream_usage"] = True
                model = model_class(
                    **parameters,
                    **common,
                    **extra,
                    api_key="zeek-managed-credential",
                    http_client=sync_http,
                    http_async_client=async_http,
                    max_retries=0,
                    timeout=timeout,
                )
            yield model


def invocation_options(integration_id: str, options: dict[str, Any]) -> dict[str, Any]:
    """Translate the core's native structured-output binding to each SDK's public arguments."""
    options = dict(options)
    if integration_id in {
        "chatollama",
        "chatgooglegenerativeai",
        "chatgroq",
        "chatcohere",
        "chatvertexai",
        "chatanthropicvertex",
    }:
        options.pop("strict", None)
    response = options.pop("response_format", None)
    if response is None:
        return options
    if integration_id == "chatollama":
        options["format"] = response["json_schema"]["schema"]
    elif integration_id in {"chatgooglegenerativeai", "chatvertexai"}:
        options["response_mime_type"] = "application/json"
        options["response_schema"] = response["json_schema"]["schema"]
    elif integration_id == "chatanthropicvertex":
        options["output_config"] = {
            "format": {"type": "json_schema", "schema": response["json_schema"]["schema"]}
        }
    elif integration_id == "chatcohere":
        options["response_format"] = {
            "type": "json_object",
            "schema": response["json_schema"]["schema"],
        }
    else:
        options["response_format"] = response
    return options


async def discover_models(
    integration_id: str, parameters: dict[str, Any], broker: Any, reject: Any
) -> Any:
    """List native model metadata without constructing a chat model or generating tokens."""
    http = http_module_for(integration_id)
    if integration_id == "chatapplefoundationmodels":
        afm = importlib.import_module("applefoundationmodels")
        if afm.Session.check_availability() != afm.Availability.AVAILABLE:
            raise ValueError("Enable Apple Intelligence and finish downloading the system model.")
        yield {"name": "system", "display_name": "Apple Foundation Models"}
        return
    if integration_id == "chatwatsonx":
        adapter = importlib.import_module(
            "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_watsonx"
            if __package__
            else "sdk_worker_watsonx"
        )
        async with http.AsyncClient(transport=broker, trust_env=False) as async_http:
            async for model in adapter.discover(parameters, async_http):
                yield model
        return
    if integration_id == "chatseekrflow":
        adapter = importlib.import_module(
            "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_seekrflow"
            if __package__
            else "sdk_worker_seekrflow"
        )
        async with http.AsyncClient(transport=broker, trust_env=False) as async_http:
            async for model in adapter.discover(parameters, async_http):
                yield model
        return
    if integration_id == "chatcohere":
        adapter = importlib.import_module(
            "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_cohere"
            if __package__
            else "sdk_worker_cohere"
        )
        async with http.AsyncClient(transport=broker, trust_env=False) as async_http:
            async for model in adapter.discover(parameters, async_http):
                yield model
        return
    if integration_id == "chatwriter":
        sdk = importlib.import_module("writerai")
        async with http.AsyncClient(transport=broker, trust_env=False) as async_http:
            async with sdk.AsyncWriter(
                api_key="zeek-managed-credential",
                base_url=parameters["base_url"],
                timeout=parameters["timeout"],
                max_retries=0,
                http_client=async_http,
            ) as client:
                response = await client.models.list()
                for model in response.models:
                    yield {"name": model.id, "display_name": model.name}
        return
    if integration_id == "chatgooglegenerativeai":
        genai = importlib.import_module("google.genai")
        async with http.AsyncClient(transport=broker, trust_env=False) as async_http:
            with http.Client(transport=reject, trust_env=False) as sync_http:
                client = genai.Client(
                    api_key="zeek-managed-credential",
                    vertexai=False,
                    http_options={
                        "base_url": parameters["base_url"],
                        "api_version": "v1beta",
                        "httpx_client": sync_http,
                        "httpx_async_client": async_http,
                        "retry_options": {"attempts": 1},
                        "timeout": int(parameters["timeout"] * 1000),
                    },
                )
                try:
                    pager = await client.aio.models.list(config={"page_size": 100})
                    async for model in pager:
                        yield {
                            "name": model.name,
                            "display_name": model.display_name,
                            "max_input_tokens": model.input_token_limit,
                            "max_output_tokens": model.output_token_limit,
                            "reasoning": getattr(model, "thinking", None),
                        }
                finally:
                    await client.aio.aclose()
                    client.close()
    elif integration_id == "chatollama":
        ollama = importlib.import_module("ollama")
        client = ollama.AsyncClient(
            host=parameters["base_url"],
            transport=broker,
            trust_env=False,
            timeout=parameters["timeout"],
        )
        response = await client.list()
        for model in response.models:
            yield {"name": model.model}
    else:
        raise ValueError("Native discovery is not registered for this integration.")
