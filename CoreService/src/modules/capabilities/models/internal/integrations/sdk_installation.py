"""Explicit current-version SDK installation without mutating configured runtime references."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.files.api.package_installation import require_plain_ancestors
from zeekagent.modules.capabilities.models.internal.integrations.sdk_bundle import bundled_plan
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
    SDKRuntimePlan,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import SDKResolver
from zeekagent.sdk_catalog import SDK_ADAPTERS


class SDKInstaller:
    def __init__(self, data_dir: Path, *, bundle_dir: Path | None = None) -> None:
        self.environments = SDKEnvironments(data_dir)
        self.resolver = SDKResolver(data_dir)
        self.bundle_dir = bundle_dir or Path(sys.base_prefix) / "provider-sdk-bundle"

    def inspect(self, integration_id: str) -> SDKRuntimePlan | None:
        if integration_id not in SDK_ADAPTERS:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Unknown SDK integration.", 422)
        pointer = self.environments.root / "selected" / f"{integration_id}.json"
        require_plain_ancestors(pointer)
        if not pointer.exists():
            return None
        with pointer.open("rb") as stream:
            raw = stream.read(1024)
        reference = json.loads(raw)["sdk_runtime_ref"]
        self.environments.resolve(reference, integration_id)
        manifest = self.environments.directory(reference) / "manifest.json"
        with manifest.open("rb") as stream:
            return SDKRuntimePlan.model_validate_json(stream.read(1024 * 1024 + 1))

    async def install(
        self,
        integration_id: str,
        limits: InstallationSettings,
        *,
        upgrade: bool = False,
        proxy: str | None = None,
    ) -> SDKRuntimePlan:
        try:
            previous = await asyncio.to_thread(self.inspect, integration_id)
        except ServiceError as error:
            if error.details.get("reason") != "sdk_runtime_not_installed":
                raise
            previous = None
            if not upgrade:
                frozen = await asyncio.to_thread(bundled_plan, integration_id, self.bundle_dir)
                if frozen is None or frozen.reference != error.details["sdk_runtime_ref"]:
                    raise
                await self.environments.install(
                    frozen, limits, wheelhouse=self.bundle_dir / "wheels"
                )
                # A concurrent selection must survive a restore of the original lock.
                return frozen
        if previous is not None and not upgrade:
            return previous
        plan = (
            None
            if upgrade
            else await asyncio.to_thread(bundled_plan, integration_id, self.bundle_dir)
        )
        if plan is None:
            plan = await self.resolver.resolve(integration_id, limits, proxy=proxy)
            await self.environments.install(plan, limits, proxy=proxy)
        else:
            await self.environments.install(plan, limits, wheelhouse=self.bundle_dir / "wheels")

        def publish() -> None:
            directory = self.environments.root / "selected"
            require_plain_ancestors(directory)
            directory.mkdir(exist_ok=True)
            pointer = directory / f"{integration_id}.json"
            require_plain_ancestors(pointer)
            descriptor, pending = tempfile.mkstemp(prefix="selection-", dir=directory)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    json.dump({"sdk_runtime_ref": plan.reference}, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(pending, pointer)
            finally:
                Path(pending).unlink(missing_ok=True)

        # The pointer is a convenience for future installations, never a live provider binding.
        from zeekagent.modules.contracts.api.threads import joined_thread

        await joined_thread(publish)
        return plan
