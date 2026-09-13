"""Explicit installation of reviewed, hashed SDK dependency plans."""

import argparse
import asyncio
import json
import os
import platform
import sys
from importlib.resources import files
from pathlib import Path

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.integrations.sdk_environments import SDKEnvironments, SDKRuntimePlan
from zeekagent.sdk_catalog import SDK_ADAPTERS


def main(arguments: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="zeekagent provider-runtime")
    parser.add_argument("action", choices=["validate", "install"])
    parser.add_argument(
        "plan",
        help="Reviewed JSON lock path, or a builtin SDK integration ID for its platform lock.",
    )
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--timeout-seconds", type=int, help="Dependency installation timeout.")
    parser.add_argument("--verbose", action="store_true", help="Show dependency installer output.")
    parser.add_argument(
        "--proxy-env", help="Explicit environment variable containing the installer proxy URL."
    )
    options = parser.parse_args(arguments)
    try:
        source = (
            files("zeekagent").joinpath(
                f"data/sdk-runtime-locks/{options.plan}-{sys.platform}-{platform.machine().lower()}.json"
            )
            if options.plan in SDK_ADAPTERS
            else Path(options.plan)
        )
        with source.open("rb") as stream:
            data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError("SDK plan exceeds its size limit.")
        plan = SDKRuntimePlan.model_validate_json(data)
        proxy = os.environ.get(options.proxy_env) if options.proxy_env else None
        if options.proxy_env and not proxy:
            raise ValueError("The selected proxy environment variable is missing.")
        settings = AppSettings.from_environment()
        if options.data_dir is not None:
            settings.data_dir = options.data_dir
        if options.timeout_seconds is not None:
            settings.installations.install_timeout_seconds = options.timeout_seconds
        if options.action == "install":

            async def output(stream: str, data: bytes) -> None:
                sys.stderr.write(data.decode("utf-8", errors="replace"))
                sys.stderr.flush()

            asyncio.run(
                SDKEnvironments(settings.data_dir).install(
                    plan,
                    settings.installations,
                    output=output if options.verbose else None,
                    proxy=proxy,
                )
            )
        print(json.dumps({"sdk_runtime_ref": plan.reference, "action": options.action}))
    except (OSError, ValueError, ServiceError):
        parser.exit(1, "SDK plan validation or installation failed; check the lock and platform.\n")
