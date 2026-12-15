"""Merge exact SDK reference profiles into missing catalog metadata without executing SDK code."""

import ast
import importlib.metadata as metadata
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.providers import DiscoveredModel, ModelMetadataSource, ProviderDefinition
from zeekagent.modules.capabilities.files.api.package_installation import require_plain_ancestors
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
)
from zeekagent.modules.contracts.api.threads import joined_thread
from zeekagent.sdk_catalog import SDK_ADAPTERS

_FIELDS = (
    "context_window_tokens",
    "context_window_kind",
    "max_input_tokens",
    "max_output_tokens",
    "vision",
    "tool_calling",
    "structured_output",
    "reasoning",
    "reasoning_effort_levels",
    "reasoning_effort_default",
    "image_media_types",
    "input_modalities",
    "output_modalities",
)
_EFFORT = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


@lru_cache(maxsize=32)
def _read_profiles(path: str, modified: int, size: int) -> dict[str, Any]:
    if size > 8 * 1024 * 1024:
        return {}
    # These files contain a generated literal, not a supported executable extension point.
    # Never import/eval package code just to obtain initial form values.
    with Path(path).open("rb") as stream:
        raw = stream.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        return {}
    tree = ast.parse(raw.decode("utf-8"))
    for node in tree.body:
        targets: list[ast.expr]
        if isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        elif isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == "_PROFILES" for target in targets):
            result = ast.literal_eval(value) if value is not None else None
            return result if isinstance(result, dict) else {}
    return {}


def _sdk_catalog(provider: ProviderDefinition, data_dir: Path) -> tuple[dict[str, Any], str, str]:
    identifier = provider.integration_id
    if identifier is None:
        identifier = "chatanthropic" if provider.protocol == "anthropic_messages" else "chatopenai"
        if provider.protocol not in {"anthropic_messages", "openai_chat", "openai_responses"}:
            return {}, "", ""
    adapter = SDK_ADAPTERS.get(identifier)
    if adapter is None:
        return {}, "", ""
    if provider.sdk_runtime_ref:
        environments = SDKEnvironments(data_dir)
        _, plan = environments.resolve_runtime(provider.sdk_runtime_ref, identifier)
        adapter = plan.adapter
        root = environments.directory(provider.sdk_runtime_ref) / "environment"
        libraries = [root / "Lib" / "site-packages", *root.glob("lib/python*/site-packages")]
        for library in libraries:
            require_plain_ancestors(library)
        distribution = next(
            iter(metadata.distributions(name=adapter[0], path=[str(p) for p in libraries])), None
        )
        if distribution is None:
            return {}, "", ""
    else:
        distribution = metadata.distribution(adapter[0])
    package, module = adapter[0], adapter[1].split(".")[0]
    path = Path(str(distribution.locate_file(f"{module}/data/_profiles.py")))
    require_plain_ancestors(path)
    stat = path.stat()
    return _read_profiles(str(path), stat.st_mtime_ns, stat.st_size), package, distribution.version


def _positive(value: Any) -> bool:
    return type(value) is int and 0 < value <= 2**53 - 1


def _profile_values(value: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for direction in ("input", "output"):
        known = [
            name
            for name in ("text", "image", "audio", "video", "pdf")
            if isinstance(value.get(f"{name}_{direction}s"), bool)
        ]
        if known:
            result[f"{direction}_modalities"] = [
                name for name in known if value[f"{name}_{direction}s"]
            ]
    # A catalog may contain embeddings, image generators or audio-only models as well.
    if value.get("text_outputs") is False:
        return result
    if _positive(value.get("max_input_tokens")):
        result.update(context_window_tokens=value["max_input_tokens"], context_window_kind="shared")
    if _positive(value.get("max_output_tokens")):
        result["max_output_tokens"] = value["max_output_tokens"]
    for target, source in (
        ("vision", "image_inputs"),
        ("tool_calling", "tool_calling"),
        ("structured_output", "structured_output"),
        ("reasoning", "reasoning_output"),
    ):
        if isinstance(value.get(source), bool):
            result[target] = value[source]
    levels = value.get("reasoning_effort_levels")
    if isinstance(levels, list) and all(
        isinstance(level, str) and _EFFORT.fullmatch(level) for level in levels
    ):
        result["reasoning_effort_levels"] = list(dict.fromkeys(levels))
    default = value.get("reasoning_effort_default")
    if isinstance(default, str) and _EFFORT.fullmatch(default):
        if (
            not result.get("reasoning_effort_levels")
            or default in result["reasoning_effort_levels"]
        ):
            result["reasoning_effort_default"] = default
    return result


def _enrich(
    models: dict[str, DiscoveredModel],
    provider: ProviderDefinition,
    data_dir: Path,
) -> dict[str, DiscoveredModel]:
    try:
        profiles, package, version = _sdk_catalog(provider, data_dir)
    except (
        OSError,
        ValueError,
        SyntaxError,
        RecursionError,
        metadata.PackageNotFoundError,
        ServiceError,
    ):
        # Baselines are optional, not SDK admission or proof that inference is available.
        profiles, package, version = {}, "", ""
    enriched = {}
    for name, model in models.items():
        fields = model.model_dump(mode="json")
        sources = list(model.metadata_sources)
        if model.max_input_tokens is not None and model.context_window_tokens is None:
            fields.update(context_window_tokens=model.max_input_tokens, context_window_kind="input")
        known = [key for key in _FIELDS if fields.get(key) is not None]
        if known and not sources:
            sources.append(
                ModelMetadataSource(kind="provider", label="Provider model API", fields=known)
            )
        # Only the documented Google resource prefix is normalized. No alias/family guessing.
        key = name.removeprefix("models/") if provider.protocol == "google_genai" else name
        reference = profiles.get(key)
        applied = []
        known_window = fields.get("context_window_tokens") is not None
        if isinstance(reference, dict):
            for field, value in _profile_values(reference).items():
                if field in {"context_window_tokens", "context_window_kind"} and known_window:
                    continue
                if fields.get(field) is None:
                    fields[field] = value
                    applied.append(field)
        # Never contradict explicit provider support or mix an SDK effort with a known API ladder.
        for field in ("reasoning_effort_levels", "reasoning_effort_default"):
            if fields.get("reasoning") is not True and field in applied:
                fields[field] = None
                applied.remove(field)
        levels = fields.get("reasoning_effort_levels")
        default = fields.get("reasoning_effort_default")
        if default is not None and levels is not None and default not in levels:
            fields["reasoning_effort_default"] = None
            if "reasoning_effort_default" in applied:
                applied.remove("reasoning_effort_default")
        if "input_modalities" in applied and model.vision is not None:
            modalities = [item for item in fields["input_modalities"] if item != "image"]
            fields["input_modalities"] = [*modalities, "image"] if model.vision else modalities
        if applied:
            sources.append(
                ModelMetadataSource(kind="sdk", label=package, version=version, fields=applied)
            )
        fields["metadata_sources"] = [source.model_dump(mode="json") for source in sources]
        enriched[name] = DiscoveredModel.model_validate(fields)
    return enriched


async def enrich_model_metadata(
    models: dict[str, DiscoveredModel],
    provider: ProviderDefinition,
    data_dir: Path,
) -> dict[str, DiscoveredModel]:
    """Read installed reference data off-loop; never probe a model or install an SDK."""
    result = await joined_thread(lambda: _enrich(models, provider, data_dir))
    return cast(dict[str, DiscoveredModel], result)
