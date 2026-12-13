"""Native protocol clients in an immutable SDK environment, with owner-brokered HTTP."""

import importlib
from contextlib import asynccontextmanager
from typing import Any


@asynccontextmanager
async def core_model(parameters: dict[str, Any], broker: Any, reject: Any) -> Any:
    parameters = dict(parameters)
    protocol = parameters.pop("protocol")
    azure = parameters.pop("azure_openai", None)
    parameters.pop("context_window_tokens")
    timeout = parameters.pop("timeout")
    endpoint = parameters.pop("base_url")
    sdk = importlib.import_module("anthropic" if protocol == "anthropic_messages" else "openai")
    client_type = sdk.AsyncAnthropic if protocol == "anthropic_messages" else sdk.AsyncOpenAI
    annotation = client_type.__init__.__annotations__.get("http_client", "")
    http = importlib.import_module("httpx2" if "httpx2" in str(annotation) else "httpx")
    options = {"api_key": "zeek-managed-credential", "max_retries": 0, "timeout": timeout}
    common = {"cache": False, "output_version": "v1", "streaming": True, "max_retries": 0}
    async with http.AsyncClient(transport=broker, trust_env=False) as async_http:
        with http.Client(transport=reject, trust_env=False) as sync_http:
            if protocol == "anthropic_messages":
                module = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.anthropic_model"
                    if __package__
                    else "anthropic_model"
                )
                options.update(base_url=endpoint, webhook_key="")
                if sdk.__version__.startswith("1."):
                    options["auth_token"] = ""
                async with sdk.AsyncAnthropic(**options, http_client=async_http) as async_client:
                    with sdk.Anthropic(**options, http_client=sync_http) as client:
                        yield module.ManagedChatAnthropic(
                            **parameters,
                            **common,
                            api_key="zeek-managed-credential",
                            base_url=endpoint,
                            timeout=timeout,
                            managed_sync_client=client,
                            managed_async_client=async_client,
                        )
                return
            module = importlib.import_module("langchain_openai")
            if azure is not None:
                options.update(
                    azure_endpoint=endpoint,
                    azure_deployment=parameters["model"],
                    api_version=azure["api_version"],
                    azure_ad_token=None,
                    organization="",
                    project="",
                )
                sync_type, async_type = sdk.AzureOpenAI, sdk.AsyncAzureOpenAI
                model_type = module.AzureChatOpenAI
                model_options = {
                    "azure_endpoint": endpoint,
                    "azure_deployment": parameters["model"],
                    "api_version": azure["api_version"],
                    "base_url": None,
                    "azure_ad_token": None,
                    "azure_ad_token_provider": None,
                    "azure_ad_async_token_provider": None,
                    "disabled_params": {},
                }
            else:
                options.update(
                    base_url=endpoint,
                    organization="",
                    project="",
                    admin_api_key="",
                    webhook_secret="",
                )
                sync_type, async_type = sdk.OpenAI, sdk.AsyncOpenAI
                model_type = importlib.import_module(
                    "zeekagent.modules.capabilities.models.internal.integrations.openai_model"
                    if __package__
                    else "openai_model"
                ).ManagedChatOpenAI
                model_options = {"base_url": endpoint}
            async with async_type(**options, http_client=async_http) as async_client:
                with sync_type(**options, http_client=sync_http) as client:
                    yield model_type(
                        **parameters,
                        **common,
                        **model_options,
                        api_key="zeek-managed-credential",
                        organization="",
                        timeout=timeout,
                        client=client.chat.completions,
                        async_client=async_client.chat.completions,
                        root_client=client,
                        root_async_client=async_client,
                        use_responses_api=protocol == "openai_responses",
                        stream_usage=True,
                        use_previous_response_id=False,
                        store=False,
                    )
