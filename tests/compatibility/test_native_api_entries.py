"""Exercise each public entry on two isolated, empty services.

These cases test admission and the empty resource view, not the whole life
cycle of an operation. Successful writes have separate workflow scenarios.
"""

import json
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import native_client
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Requires a built native service."
)
ROOT = Path(__file__).resolve().parents[2]


def entries():
    spec = json.loads((ROOT / "contracts/api/openapi/openapi.json").read_text(encoding="utf-8"))
    for path, item in spec["paths"].items():
        for method, entry in item.items():
            if isinstance(entry, dict) and (name := entry.get("operationId")):
                yield pytest.param(method.upper(), path, entry, id=name)


@pytest.fixture(scope="module")
def services(tmp_path_factory):
    root = tmp_path_factory.mktemp("interface")
    home = root / "home"
    with pytest.MonkeyPatch.context() as env:
        env.setenv("ZEEK_USER_HOME", str(home))
        application = create_app(
            AppSettings(data_dir=root / "original", user_home=home), start_executor=True
        )
        with (
            TestClient(
                application, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
            ) as original,
            native_client(root / "candidate") as candidate,
        ):
            yield original, candidate


def fetch(client, method, template, name):
    path = re.sub(r"\{[^{}]+\}", "not-present", template)
    if name == "streamEvents":
        path += "?session_id=one&run_id=two"
    if method == "GET":
        return client.get(path)
    headers = {"Idempotency-Key": "boundary-" + name, "If-Match": '"1"'}
    if method == "DELETE":
        return client.delete(path, headers=headers)
    return client.request(method, path, json=[], headers=headers)


def shape(response, entry):
    assert response.status_code < 500, response.status_code
    assert str(response.status_code) in entry["responses"]
    value = response.json()
    if not response.is_success:
        assert_design_schema("ErrorResponse", value)
        assert response.headers["X-Request-ID"] == value["error"]["request_id"]
        return response.status_code, value["error"]["code"]
    schema = entry["responses"][str(response.status_code)]["content"]["application/json"]["schema"]
    if "$ref" in schema:
        assert_design_schema(schema["$ref"].rsplit("/", 1)[1], value)
    return response.status_code, sorted(value), "etag" in response.headers


@pytest.mark.parametrize(("method", "template", "entry"), list(entries()))
def test_empty_profile_entry_contract(services, method, template, entry):
    source, native = services
    name = entry["operationId"]
    expected = fetch(source, method, template, name)
    actual = fetch(native, method, template, name)
    assert shape(actual, entry) == shape(expected, entry)


@pytest.mark.parametrize("suffix", ["", "/chatanthropictools"])
def test_integration_catalog_validators_describe_the_actual_available_content(services, suffix):
    from zeekagent.domain.serialization import content_digest

    for client in services:
        reply = client.get("/api/v1/provider-integrations" + suffix).raise_for_status()
        assert reply.headers.get("etag") == f'"{content_digest(reply.json())}"'
