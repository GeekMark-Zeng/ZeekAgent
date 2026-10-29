"""Expose only the bundled SDK plans to Studio's owned runtime installer."""

import argparse
import asyncio
import json
import os
import platform
import sys
from importlib.resources import files
from pathlib import Path


def execute(integration_id: str, action: str, data_dir: Path, proxy_env: str | None) -> dict:
    from zeekagent.domain.errors import ServiceError
    from zeekagent.domain.installations import InstallationSettings
    from zeekagent.modules.capabilities.models.api.sdk_environments import SDKEnvironments, SDKRuntimePlan
    from zeekagent.sdk_catalog import SDK_ADAPTERS

    if integration_id not in SDK_ADAPTERS:
        raise ValueError("Unsupported SDK integration.")
    source = files("zeekagent").joinpath(
        f"data/sdk-runtime-locks/{integration_id}-{sys.platform}-{platform.machine().lower()}.json"
    )
    with source.open("rb") as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("Bundled SDK plan exceeds its limit.")
    plan = SDKRuntimePlan.model_validate_json(data)
    if plan.integration_id != integration_id:
        raise ValueError("Bundled SDK plan identity does not match.")
    environments = SDKEnvironments(data_dir)
    if action == "install":
        proxy = os.environ.get(proxy_env) if proxy_env else None
        if proxy_env and not proxy:
            raise ValueError("The selected proxy environment variable is missing.")
        asyncio.run(environments.install(plan, InstallationSettings(), proxy=proxy))
    try:
        environments.resolve(plan.reference, integration_id)
        installed = True
    except ServiceError:
        installed = False
    if action == "install" and not installed:
        raise ValueError("The SDK environment did not become ready.")
    return {
        "integration_id": integration_id,
        "sdk_runtime_ref": plan.reference,
        "installed": installed,
        "packages": len(plan.requirements.packages),
        "system": plan.system,
        "machine": plan.machine,
        "source_builds": plan.source_builds,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["inspect", "install"])
    parser.add_argument("integration_id")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--proxy-env")
    options = parser.parse_args()
    try:
        result = execute(options.integration_id, options.action, options.data_dir, options.proxy_env)
    except Exception:
        # Installation errors must not echo proxy values or inherited credentials.
        parser.exit(1, "SDK setup failed. Check the bundled plan, platform, network, and selected proxy variable.\n")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
