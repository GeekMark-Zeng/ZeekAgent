"""Known SDK baselines are optional discovery evidence, never execution grants."""

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    local_model,
    native_client,
    post,
    provider,
    wait_job,
)
from tests.compatibility.test_native_model_jobs import pytestmark as pytestmark


def catalog(tmp_path, protocol, rows):
    with (
        local_model(lambda *_: {"data": rows, "has_more": False}) as (endpoint, calls),
        native_client(tmp_path / "candidate") as client,
    ):
        configured = provider(client, endpoint, protocol=protocol)
        path = f"/providers/{configured['id']}/models"
        job = wait_job(client, post(client, path + "/discover", {}, status=202))
        assert job["status"] == "succeeded", job
        models = client.get(API + path).raise_for_status().json()
        assert_design_schema("ModelPage", models)
        assert [method for method, _, _ in calls] == ["GET"]
        return {item["name"]: item for item in models["items"]}


@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses"])
def test_exact_discovered_ids_prefill_versioned_sdk_reference_fields(tmp_path, protocol):
    item = catalog(tmp_path, protocol, [{"id": "gpt-5.4"}])["gpt-5.4"]
    assert item["kind"] == "discovered" and item["capability_source"] == "discovered"
    assert item["context_window_kind"] == "shared" and item["context_window_tokens"] == 1_050_000
    assert item["max_input_tokens"] is None and item["max_output_tokens"] == 128_000
    assert item["vision"] and item["tool_calling"] and item["structured_output"]
    assert item["reasoning_effort_levels"] == ["none", "low", "medium", "high", "xhigh"]
    (source,) = item["metadata_sources"]
    assert source["kind"] == "sdk" and source["label"] == "langchain-openai"
    assert source["version"] == "1.8.9" and "reasoning_effort_levels" in source["fields"]


def test_non_text_profile_only_fills_declared_modalities(tmp_path):
    item = catalog(tmp_path, "openai_chat", [{"id": "gpt-image-2"}])["gpt-image-2"]
    assert item["input_modalities"] == ["text", "image", "pdf"]
    assert item["output_modalities"] == ["image"]
    assert item["tool_calling"] is None and item["reasoning"] is None
    assert item["context_window_tokens"] is None


@pytest.mark.parametrize("model", ["gpt-5.4-other", "GPT-5.4", "claude-opus-4-6"])
def test_different_names_or_protocols_do_not_acquire_an_sdk_baseline(tmp_path, model):
    item = catalog(tmp_path, "openai_chat", [{"id": model}])[model]
    assert item["metadata_sources"] == [] and item["max_output_tokens"] is None
    assert item["tool_calling"] is None and item["input_modalities"] is None


def test_anthropic_api_limits_and_explicit_false_take_priority_over_the_sdk(tmp_path):
    name = "claude-opus-4-6"
    item = catalog(
        tmp_path,
        "anthropic_messages",
        [
            {
                "id": name,
                "max_input_tokens": 64000,
                "max_tokens": 8000,
                "capabilities": {
                    "image_input": {"supported": False},
                    "thinking": {"supported": False},
                },
            }
        ],
    )[name]
    assert item["context_window_kind"] == "input" and item["context_window_tokens"] == 64000
    assert item["max_output_tokens"] == 8000 and item["vision"] is False
    assert item["reasoning"] is False and item["reasoning_effort_levels"] is None
    assert item["reasoning_effort_default"] is None
    assert item["tool_calling"] is True and "image" not in item["input_modalities"]
    observed, baseline = item["metadata_sources"]
    assert observed["kind"] == "provider" and "vision" in observed["fields"]
    assert baseline["kind"] == "sdk" and baseline["label"] == "langchain-anthropic"
    assert baseline["version"] == "1.9.1"
    assert not {"reasoning_effort_levels", "vision", "max_output_tokens"} & set(baseline["fields"])


def test_a_provider_effort_ladder_cannot_inherit_an_incompatible_default(tmp_path):
    name = "claude-opus-4-6"
    item = catalog(
        tmp_path,
        "anthropic_messages",
        [
            {
                "id": name,
                "capabilities": {
                    "thinking": {"supported": True},
                    "effort": {"supported": True, "low": {"supported": True}},
                },
            }
        ],
    )[name]
    assert item["reasoning"] is True and item["reasoning_effort_levels"] == ["low"]
    assert item["reasoning_effort_default"] is None
    assert "reasoning_effort_default" not in item["metadata_sources"][1]["fields"]
