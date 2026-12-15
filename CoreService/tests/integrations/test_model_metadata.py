"""SDK references fill missing form data without executing code or replacing evidence."""

from types import SimpleNamespace

import pytest

from tests.integrations.sdk_fixtures import host_runtime
from tests.integrations.test_models import binding
from zeekagent.domain.providers import DiscoveredModel
from zeekagent.modules.capabilities.models.api.model_metadata import enrich_model_metadata
from zeekagent.modules.capabilities.models.api.sdk_environments import SDKEnvironments
from zeekagent.modules.capabilities.models.internal.integrations import model_metadata


@pytest.fixture
def reference(tmp_path, monkeypatch):
    root = tmp_path / "installed"
    path = root / "langchain_openai/data/_profiles.py"
    path.parent.mkdir(parents=True)
    data = {
        "exact-model": {
            "max_input_tokens": 128000,
            "max_output_tokens": 16000,
            "image_inputs": True,
            "tool_calling": True,
            "structured_output": True,
            "reasoning_output": True,
            "reasoning_effort_levels": ["low", "medium", "high"],
            "reasoning_effort_default": "medium",
            "text_inputs": True,
            "text_outputs": True,
            "audio_inputs": False,
        },
    }
    path.write_text(
        "raise RuntimeError('SDK code must never run')\n_PROFILES = " + repr(data), encoding="utf-8"
    )
    distribution = SimpleNamespace(version="9.8.7", locate_file=lambda relative: root / relative)
    monkeypatch.setattr(model_metadata.metadata, "distribution", lambda name: distribution)
    return root, path, data, distribution


async def test_exact_sdk_reference_prefills_editable_values_with_versioned_provenance(
    reference, tmp_path
):
    original = DiscoveredModel(kind="discovered", name="exact-model")
    result = await enrich_model_metadata(
        {original.name: original}, binding("openai_chat").provider, tmp_path
    )
    model = result[original.name]
    assert model.context_window_tokens == 128000 and model.context_window_kind == "shared"
    assert model.max_output_tokens == 16000
    assert model.vision is True and model.tool_calling is True and model.structured_output is True
    assert model.reasoning_effort_levels == ["low", "medium", "high"]
    assert model.reasoning_effort_default == "medium"
    assert model.input_modalities == ["text", "image"]
    assert model.metadata_sources[0].kind == "sdk"
    assert model.metadata_sources[0].label == "langchain-openai"
    assert model.metadata_sources[0].version == "9.8.7"
    assert "reasoning_effort_levels" in model.metadata_sources[0].fields
    assert original.context_window_tokens is None and original.metadata_sources == []


async def test_provider_values_and_explicit_false_take_priority_over_sdk_data(reference, tmp_path):
    original = DiscoveredModel(
        kind="discovered",
        name="exact-model",
        max_input_tokens=64000,
        max_output_tokens=8000,
        vision=False,
        tool_calling=False,
        reasoning=True,
        reasoning_effort_levels=["high"],
    )
    result = (
        await enrich_model_metadata(
            {original.name: original}, binding("openai_chat").provider, tmp_path
        )
    )[original.name]
    assert result.context_window_tokens == 64000 and result.context_window_kind == "input"
    assert (
        result.max_output_tokens == 8000 and result.vision is False and result.tool_calling is False
    )
    assert result.reasoning_effort_levels == ["high"] and result.reasoning_effort_default is None
    assert result.structured_output is True
    assert "image" not in result.input_modalities
    assert result.metadata_sources[0].kind == "provider"
    assert "vision" in result.metadata_sources[0].fields
    assert "vision" not in result.metadata_sources[1].fields


async def test_unknown_or_variant_ids_do_not_inherit_a_family_profile(reference, tmp_path):
    original = DiscoveredModel(kind="discovered", name="exact-model-new")
    result = await enrich_model_metadata(
        {original.name: original}, binding("openai_chat").provider, tmp_path
    )
    assert result[original.name] == original


async def test_nonliteral_profile_code_is_not_executed(reference, tmp_path):
    _, path, _, _ = reference
    marker = tmp_path / "must-not-exist"
    path.write_text(
        f"_PROFILES = __import__('pathlib').Path({str(marker)!r}).touch()", encoding="utf-8"
    )
    original = DiscoveredModel(kind="discovered", name="exact-model")
    result = await enrich_model_metadata(
        {original.name: original}, binding("openai_chat").provider, tmp_path
    )
    assert result[original.name] == original
    assert not marker.exists()


async def test_selected_runtime_is_used_instead_of_the_host_sdk(reference, tmp_path, monkeypatch):
    root, _, _, distribution = reference
    provider = binding("openai_chat").provider.model_copy(
        update={
            "integration_id": "chatopenai",
            "sdk_runtime_ref": "sdk_" + "a" * 64,
        }
    )
    requested = []
    monkeypatch.setattr(SDKEnvironments, "directory", lambda *args: root)

    def selected_runtime(*args):
        requested.append(args[1:])
        return host_runtime(*args)

    monkeypatch.setattr(SDKEnvironments, "resolve_runtime", selected_runtime)
    monkeypatch.setattr(model_metadata.metadata, "distributions", lambda **kwargs: [distribution])
    monkeypatch.setattr(
        model_metadata.metadata, "distribution", lambda name: pytest.fail("Host SDK used")
    )
    result = await enrich_model_metadata(
        {"exact-model": DiscoveredModel(kind="discovered", name="exact-model")}, provider, tmp_path
    )
    assert requested == [(provider.sdk_runtime_ref, "chatopenai")]
    assert result["exact-model"].metadata_sources[0].version == "9.8.7"


async def test_non_chat_models_keep_modalities_without_receiving_a_chat_capacity(
    reference, tmp_path
):
    _, path, _, _ = reference
    path.write_text(
        "_PROFILES = {'image-only': {'text_outputs': False, 'image_outputs': True, "
        "'max_input_tokens': 1000, 'max_output_tokens': 500}}",
        encoding="utf-8",
    )
    result = await enrich_model_metadata(
        {"image-only": DiscoveredModel(kind="discovered", name="image-only")},
        binding("openai_chat").provider,
        tmp_path,
    )
    assert result["image-only"].output_modalities == ["image"]
    assert result["image-only"].context_window_tokens is None
    assert result["image-only"].max_output_tokens is None
