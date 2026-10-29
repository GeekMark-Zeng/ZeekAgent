"""SeekrFlow discovery preserves actual IDs and rejects invalid or repeated lists."""

import httpx2
import pytest

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_discovery import (
    discover_sdk_models,
)

pytestmark = pytest.mark.parametrize("common_sdk", ["chatseekrflow"], indirect=True)


async def authorize():
    pass


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"data": None},
        {"data": [{"id": "one", "object": "model"}] * 2},
        {"data": [{"id": "", "object": "model"}]},
    ],
)
async def test_seekrflow_rejects_invalid_model_lists(common_sdk, credentials, body):
    root, identifier, reference = common_sdk
    definition = selected_sdk(identifier, reference).provider
    async with provider_clients(
        definition,
        None,
        credentials,
        authorize,
        discovery=True,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=body)),
    ) as clients:
        with pytest.raises(ServiceError):
            await discover_sdk_models(definition, root, clients.http, authorize, 30)


async def test_seekrflow_list_uses_ids_and_keeps_capabilities_unknown(common_sdk, credentials):
    root, identifier, reference = common_sdk
    definition = selected_sdk(identifier, reference).provider
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            200,
            json={
                "data": [
                    {
                        "id": "deployed-model",
                        "name": "Display label",
                        "object": "model",
                        "type": "chat",
                    }
                ]
            },
        )

    async with provider_clients(
        definition,
        None,
        credentials,
        authorize,
        discovery=True,
        transport=httpx2.MockTransport(respond),
    ) as clients:
        models = await discover_sdk_models(definition, root, clients.http, authorize, 30)
    assert len(sent) == 1
    assert sent[0].method == "GET"
    assert sent[0].url.path == "/v1/flow/pt-models"
    assert list(models) == ["deployed-model"]
    assert models["deployed-model"].display_name == "Display label"
    assert models["deployed-model"].vision is None
    assert models["deployed-model"].reasoning is None
