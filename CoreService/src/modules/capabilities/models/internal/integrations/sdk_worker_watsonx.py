"""Native Watsonx payload and SSE helpers with owned, explicitly scoped HTTP."""

import importlib
from contextlib import aclosing, asynccontextmanager
from types import SimpleNamespace
from typing import Any
from urllib.parse import urljoin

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


@asynccontextmanager
async def watsonx_model(
    model_class: Any, parameters: dict[str, Any], common: Any, http: Any, timeout_seconds: float
) -> Any:
    clients.verify_client_versions("chatwatsonx")
    native = importlib.import_module(
        "ibm_watsonx_ai.foundation_models.inference.fm_model_inference"
    )
    deployment = importlib.import_module(
        "ibm_watsonx_ai.foundation_models.inference.deployment_model_inference"
    )
    hrefs = importlib.import_module("ibm_watsonx_ai.href_definitions")
    pydantic = importlib.import_module("pydantic")
    target = parameters["watsonx"]
    root = parameters["base_url"].rstrip("/")
    endpoint = (
        hrefs.FM_DEPLOYMENT_CHAT_STREAM.format(root, parameters["model"])
        if target["mode"] == "deployment"
        else hrefs.FM_CHAT.format(root, "chat_stream")
    )

    async def headers() -> dict[str, str]:
        return {}

    class OwnedInference(native.FMModelInference):  # type: ignore[misc,name-defined]
        def __init__(self) -> None:
            self.model_id = parameters["model"]
            self.params = None
            self._client = SimpleNamespace(
                default_project_id=target.get("project_id"),
                default_space_id=target.get("space_id"),
                ICP_PLATFORM_SPACES=False,
                _aget_headers=headers,
                _params=lambda **kwargs: {"version": target["api_version"]},
                _href_definitions=SimpleNamespace(get_fm_chat_href=lambda item: endpoint),
            )

        def _prepare_chat_payload(self, *args: Any, **kwargs: Any) -> Any:
            if target["mode"] == "deployment":
                return deployment.DeploymentModelInference._prepare_chat_payload(
                    self, *args, **kwargs
                )
            return super()._prepare_chat_payload(*args, **kwargs)

        @asynccontextmanager
        async def _async_stream_with_retry(self, *args: Any, **kwargs: Any) -> Any:
            async with http.stream(*args, **kwargs, timeout=timeout_seconds) as response:
                if response.status_code != 200:
                    await response.aread()
                    response.raise_for_status()
                yield response

    inference = OwnedInference()

    class OwnedWatsonx(model_class):  # type: ignore[misc]
        @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
        def validate_environment(self) -> Any:
            return self

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            kwargs = {key: value for key, value in kwargs.items() if not key.startswith("ls_")}
            kwargs.pop("strict", None)
            converted, params = self._create_message_dicts(values, stop, **kwargs)
            params = self._merge_params(params, kwargs)
            params["max_completion_tokens"] = parameters["max_tokens"]
            if parameters.get("reasoning_effort") is not None:
                params["reasoning_effort"] = parameters["reasoning_effort"]
            if parameters.get("profile", {}).get("reasoning_output"):
                params["include_reasoning"] = True
            state = projection.SyncChatProjection()
            finished = False
            stream = await inference.achat_stream(
                messages=converted,
                params=params,
                **{
                    key: kwargs[key]
                    for key in ("tools", "tool_choice", "tool_choice_option")
                    if key in kwargs
                },
            )
            async with aclosing(stream):
                async for raw in stream:
                    finished = finished or any(
                        choice.get("finish_reason") for choice in raw.get("choices", [])
                    )
                    yield state.project(raw)
            if not finished:
                raise ValueError("Watsonx stream ended before completion.")
            yield state.finish()

    yield OwnedWatsonx(
        **common,
        model_id=parameters["model"],
        params={},
        api_key="zeek-managed-credential",
        url=root,
    )


async def discover(parameters: dict[str, Any], http: Any) -> Any:
    clients.verify_client_versions("chatwatsonx")
    hrefs = importlib.import_module("ibm_watsonx_ai.href_definitions")
    httpx = importlib.import_module("httpx")
    target = parameters["watsonx"]
    root = hrefs.FM_GET_SPECS.format(parameters["base_url"].rstrip("/"))
    url = httpx.URL(root, params={"version": target["api_version"], "limit": "100"})
    seen: set[str] = set()
    while True:
        if str(url) in seen or len(seen) >= 1000:
            raise ValueError("Watsonx model discovery repeated or exceeded its page limit.")
        seen.add(str(url))
        response = await http.get(url)
        response.raise_for_status()
        raw = response.json()
        if not isinstance(raw, dict) or not isinstance(raw.get("resources"), list):
            raise ValueError("Watsonx model discovery must return resources.")
        for item in raw["resources"]:
            yield {"name": item["model_id"], "display_name": item.get("label")}
        next_page = (raw.get("next") or {}).get("href")
        if not next_page:
            return
        url = httpx.URL(urljoin(root, next_page))
        expected = httpx.URL(root)
        pairs = url.params.multi_items()
        if (
            (url.scheme, url.host, url.port, url.path)
            != (expected.scheme, expected.host, expected.port, expected.path)
            or len(dict(pairs)) != len(pairs)
            or set(dict(pairs)) - {"version", "limit", "start"}
            or url.params.get("version") != target["api_version"]
            or not url.params.get("limit", "100").isdigit()
            or not 1 <= int(url.params.get("limit", "100")) <= 1000
            or url.username
            or url.password
            or url.fragment
        ):
            raise ValueError("Watsonx model pagination changed the authorized target.")
