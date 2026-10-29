"""Gradient preserves native malformed-stream failures without exposing error text."""

import httpx2
import pytest

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_synchronous_sdk_models import authorize
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("common_sdk", ["chatgradient"], indirect=True)
@pytest.mark.parametrize("body", ["data: private-invalid-json\n\n", 'data: {"partial"'])
async def test_gradient_malformed_stream_is_a_failure_not_error_text(common_sdk, credentials, body):
    root, identifier, reference = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=body
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert "private-invalid-json" not in str(failure.value)
