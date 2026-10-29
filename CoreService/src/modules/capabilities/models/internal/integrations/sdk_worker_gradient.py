"""Use DigitalOcean's native inference SDK with owned Azure Core transport."""

import importlib
from contextlib import contextmanager
from math import ceil
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)
projection = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_sync_chat"
    if __package__
    else "sdk_worker_sync_chat"
)
requests_bridge = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_requests"
    if __package__
    else "sdk_worker_requests"
)


@contextmanager
def gradient_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    sync_http: Any,
    timeout: float,
) -> Any:
    clients.verify_client_versions("chatgradient")
    sdk = importlib.import_module("pydo.inference")
    transports = importlib.import_module("azure.core.pipeline.transport")
    messages = importlib.import_module("langchain_core.messages")
    endpoint = parameters.pop("base_url")
    effort = parameters.pop("reasoning_effort", None)
    with requests_bridge.owned_requests_session(sync_http) as session:
        transport = transports.RequestsTransport(
            session=session, session_owner=False, use_env_settings=False
        )
        with sdk.Client(
            api_key="zeek-managed-credential",
            inference_endpoint=endpoint,
            transport=transport,
            timeout=ceil(timeout),
            retry_total=0,
            retry_connect=0,
            retry_read=0,
            retry_status=0,
            redirect_max=0,
            logging_enable=False,
            connection_timeout=timeout,
            read_timeout=timeout,
        ) as client:

            class OwnedGradient(model_class):  # type: ignore[misc]
                def _stream(
                    self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
                ) -> Any:
                    params = {
                        "model": self.model_name,
                        "messages": messages.convert_to_openai_messages(values),
                        "stream": True,
                    }
                    self._update_parameters_with_model_fields(params)
                    params.update({k: v for k, v in kwargs.items() if not k.startswith("ls_")})
                    if stop is not None:
                        params["stop"] = stop
                    if effort is not None:
                        params["reasoning_effort"] = effort
                    state = projection.SyncChatProjection()
                    with client.chat.completions.create(**params) as stream:
                        for chunk in stream:
                            yield state.project(chunk)
                    yield state.finish()

            yield OwnedGradient(
                **parameters,
                **common,
                api_key="zeek-managed-credential",
                timeout=ceil(timeout),
                max_retries=0,
                stream=True,
                stream_options={"include_usage": True},
            )
