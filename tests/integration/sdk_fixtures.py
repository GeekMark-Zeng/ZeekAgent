"""Installed host interpreters and reviewed release locks for offline SDK tests."""

import sys
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

from zeekagent.adapters.models.api.sdk_environments import SDKRuntimePlan
from zeekagent.resources.sdk_catalog import SDK_ADAPTERS


def bundled(identifier):
    return SDKRuntimePlan.model_validate_json(
        files("zeekagent.resources")
        .joinpath(f"providers/sdk-runtime-locks/{identifier}-win32-amd64.json")
        .read_bytes()
    )


def host_runtime(_self, _reference, identifier):
    return Path(sys.executable), SimpleNamespace(adapter=SDK_ADAPTERS[identifier])
