"""Install current compatible provider SDKs in immutable, owned environments."""

import argparse
import asyncio
import json
import os
import platform
import sys
from pathlib import Path


def execute(
    integration_id: str, action: str, data_dir: Path, proxy_env: str | None
) -> dict:
    from packaging.utils import canonicalize_name
    from zeekagent.modules.capabilities.models.api.sdk_installation import SDKInstaller
    from zeekagent.sdk_catalog import SDK_ADAPTERS

    if integration_id not in SDK_ADAPTERS or action not in {
        "inspect",
        "install",
        "upgrade",
    }:
        raise ValueError("Unsupported SDK integration or action.")
    installer = SDKInstaller(data_dir)
    if action == "inspect":
        plan = installer.inspect(integration_id)
    else:
        from zeekagent.domain.installations import InstallationSettings

        proxy = os.environ.get(proxy_env) if proxy_env else None
        if proxy_env and not proxy:
            raise ValueError("The selected proxy environment variable is missing.")
        plan = asyncio.run(
            installer.install(
                integration_id,
                InstallationSettings(),
                upgrade=action == "upgrade",
                proxy=proxy,
            )
        )
    return {
        "integration_id": integration_id,
        "sdk_runtime_ref": plan.reference if plan else None,
        "installed": plan is not None,
        "packages": len(plan.requirements.packages) if plan else 0,
        "system": sys.platform,
        "machine": platform.machine(),
        "version": next(
            (
                p.version
                for p in plan.requirements.packages
                if canonicalize_name(p.name) == plan.adapter[0]
            ),
            None,
        )
        if plan
        else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["inspect", "install", "upgrade"])
    parser.add_argument("integration_id")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--proxy-env")
    options = parser.parse_args()
    try:
        result = execute(
            options.integration_id, options.action, options.data_dir, options.proxy_env
        )
    except Exception:
        # Installation errors must not echo proxy values or inherited credentials.
        parser.exit(
            1,
            "SDK setup failed. Check SDK compatibility, platform wheels, network, and the selected proxy variable.\n",
        )
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
