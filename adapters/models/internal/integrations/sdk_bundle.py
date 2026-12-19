"""Select release-owned offline wheels without accepting an arbitrary installation source."""

import json
import platform
import sys
from importlib.resources import files
from pathlib import Path

from zeekagent.adapters.filesystem.api.package_installation import require_plain_ancestors
from zeekagent.adapters.models.internal.integrations.sdk_environments import (
    SDKRuntimePlan,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


def bundled_plan(identifier: str, root: Path) -> SDKRuntimePlan | None:
    catalog = files("zeekagent.resources").joinpath("providers/bundled-provider-sdks.json")
    if identifier not in json.loads(catalog.read_text(encoding="utf-8")):
        return None
    if not root.exists() and not (root.parent / "studio-runtime.json").is_file():
        return None
    require_plain_ancestors(root)
    source = files("zeekagent.resources").joinpath(
        f"providers/sdk-runtime-locks/{identifier}-{sys.platform}-{platform.machine().lower()}.json"
    )
    if not source.is_file():
        return None
    plan = SDKRuntimePlan.model_validate_json(source.read_bytes())
    manifest = root / "manifest.json"
    require_plain_ancestors(manifest)
    try:
        with manifest.open("rb") as stream:
            value = json.loads(stream.read(16385))
        if (
            value.get("schema_version") != 1
            or value.get("plans", {}).get(identifier) != plan.reference
            or plan.source_builds
            or not (root / "wheels").is_dir()
        ):
            raise ValueError("Incomplete bundle")
        require_plain_ancestors(root / "wheels")
        for wheel in (root / "wheels").iterdir():
            require_plain_ancestors(wheel)
            if not wheel.is_file() or wheel.suffix != ".whl":
                raise ValueError("Unexpected bundle member")
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The bundled provider SDK is incomplete. Rebuild or reinstall Studio.",
            503,
        ) from exc
    return plan
