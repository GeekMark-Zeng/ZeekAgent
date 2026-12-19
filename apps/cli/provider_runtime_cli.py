"""Explicit installation of reviewed, hashed SDK dependency plans."""

import argparse
import asyncio
import json
import os
import platform
import sys
from importlib.resources import files
from pathlib import Path

from zeekagent.adapters.models.api.sdk_environments import (
    SDKEnvironments,
    SDKRuntimePlan,
)
from zeekagent.adapters.models.api.sdk_resolution import SDKResolver
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.resources.sdk_catalog import SDK_ADAPTERS


def main(arguments: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="zeekagent provider-runtime")
    parser.add_argument("action", choices=["validate", "install", "resolve"])
    parser.add_argument(
        "plan",
        help="Reviewed JSON lock path, or a builtin SDK integration ID for its platform lock.",
    )
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument(
        "--latest", action="store_true", help="Resolve the current compatible SDK from PyPI."
    )
    parser.add_argument(
        "--output", type=Path, help="New JSON plan path for resolve; never overwritten."
    )
    parser.add_argument("--timeout-seconds", type=int, help="Dependency installation timeout.")
    parser.add_argument("--verbose", action="store_true", help="Show dependency installer output.")
    parser.add_argument(
        "--proxy-env", help="Explicit environment variable containing the installer proxy URL."
    )
    options = parser.parse_args(arguments)
    if (options.action == "resolve") != (options.output is not None):
        parser.error("resolve requires --output; other actions do not accept it.")
    if options.latest and (options.action != "resolve" or options.plan not in SDK_ADAPTERS):
        parser.error("--latest requires resolve with a builtin integration ID.")
    try:
        source = (
            files("zeekagent.resources").joinpath(
                f"providers/sdk-runtime-locks/{options.plan}-{sys.platform}-{platform.machine().lower()}.json"
            )
            if options.plan in SDK_ADAPTERS
            else Path(options.plan)
        )
        if options.action == "resolve" and options.plan in SDK_ADAPTERS and not source.is_file():
            source = files("zeekagent.resources").joinpath(
                f"providers/sdk-runtime-locks/{options.plan}-win32-amd64.json"
            )
        if options.output is not None and options.output.exists():
            raise ValueError("The output plan already exists.")
        plan: SDKRuntimePlan | str
        if options.latest:
            plan = options.plan
        else:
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

        async def output(stream: str, data: bytes) -> None:
            sys.stderr.write(data.decode("utf-8", errors="replace"))
            sys.stderr.flush()

        if options.action == "resolve":
            plan = asyncio.run(
                SDKResolver(settings.data_dir).resolve(
                    plan,
                    settings.installations,
                    output=output if options.verbose else None,
                    proxy=proxy,
                )
            )
            with options.output.open("x", encoding="utf-8") as destination:
                json.dump(plan.model_dump(mode="json"), destination, indent=2)
                destination.write("\n")
        elif options.action == "install":
            assert isinstance(plan, SDKRuntimePlan)
            asyncio.run(
                SDKEnvironments(settings.data_dir).install(
                    plan,
                    settings.installations,
                    output=output if options.verbose else None,
                    proxy=proxy,
                )
            )
        assert isinstance(plan, SDKRuntimePlan)
        print(
            json.dumps(
                {
                    "sdk_runtime_ref": plan.reference,
                    "action": options.action,
                    **({"source_builds": plan.source_builds} if plan.source_builds else {}),
                }
            )
        )
    except (OSError, ValueError, ServiceError):
        parser.exit(
            1, "SDK resolution, validation or installation failed; check the plan and platform.\n"
        )
