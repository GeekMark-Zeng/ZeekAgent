"""Immutable, explicitly installed SDK environments with complete wheel hash locks."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import sys
from pathlib import Path
from typing import Literal, Self

from filelock import FileLock
from packaging.utils import canonicalize_name
from pydantic import Field, model_validator

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings, PluginRequirements
from zeekagent.domain.models import StrictModel
from zeekagent.domain.serialization import sha256_hex
from zeekagent.modules.capabilities.files.api.package_installation import (
    environment_python,
    prepare_dependency_environment,
    require_plain_ancestors,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_paths import runtime_root
from zeekagent.modules.capabilities.processes.api.native_process import (
    NativeExecutor,
    OutputSink,
    StreamName,
    process_environment,
)
from zeekagent.sdk_catalog import SDK_PINNED_VERSIONS, locked_adapter, reviewed_version_sets


def worker_environment(home: Path, plan: SDKRuntimePlan | None = None) -> dict[str, str]:
    environment = process_environment()
    if plan is not None:
        environment["ZEEK_SDK_ROOT"] = plan.adapter[0]
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEPATH", "HF_HOME"):
        environment[name] = str(home)
    environment.update(
        PYTHONNOUSERSITE="1",
        LANGCHAIN_TRACING_V2="false",
        LANGSMITH_TRACING="false",
        AWS_EC2_METADATA_DISABLED="true",
        ANONYMIZED_TELEMETRY="false",
    )
    return environment


class SDKRuntimePlan(StrictModel):
    schema_version: Literal["1.1"] = "1.1"
    integration_id: str
    system: Literal["win32", "linux", "darwin"]
    machine: str
    requirements: PluginRequirements
    source_builds: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    build_requirements: PluginRequirements | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def root_and_unique_packages(self) -> Self:
        names = [canonicalize_name(item.name) for item in self.requirements.packages]
        locked_adapter(self.integration_id, names)
        if len(names) != len(set(names)):
            raise ValueError(
                "SDK plans require unique packages and the selected integration package."
            )
        versions: dict[str, str] = dict(
            zip(names, (item.version for item in self.requirements.packages), strict=True)
        )
        if bool(self.source_builds) != (self.build_requirements is not None):
            raise ValueError("Source builds require an explicit build dependency lock.")
        if self.source_builds != sorted(set(self.source_builds)) or not set(
            self.source_builds
        ) <= set(names):
            raise ValueError("Source build names must be canonical, unique, sorted, and locked.")
        if self.build_requirements is not None:
            for build_package in self.build_requirements.packages:
                canonical = canonicalize_name(build_package.name)
                if canonical in versions and versions[canonical] != build_package.version:
                    raise ValueError("Build and runtime dependency versions must agree.")
        reviewed = reviewed_version_sets(self.integration_id)
        if reviewed and not any(
            all(versions.get(package) == version for package, version in required.items())
            for required in reviewed
        ):
            raise ValueError(
                f"This adapter requires SDK version {SDK_PINNED_VERSIONS[self.integration_id]} "
                "and its reviewed dependencies, or an unchanged reviewed recovery environment."
            )
        return self

    @property
    def adapter(self) -> tuple[str, str, str]:
        return locked_adapter(
            self.integration_id, {canonicalize_name(p.name) for p in self.requirements.packages}
        )

    @property
    def reference(self) -> str:
        return "sdk_" + sha256_hex(self.model_dump(mode="json"))


class SDKEnvironments:
    def __init__(self, data_dir: Path) -> None:
        self.root = runtime_root(data_dir)

    def directory(self, reference: str) -> Path:
        if re.fullmatch(r"sdk_[a-f0-9]{64}", reference) is None:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Invalid SDK runtime reference.", 422)
        legacy = self.root / reference
        require_plain_ancestors(legacy / "manifest.json")
        target = legacy if (legacy / "manifest.json").is_file() else self.root / reference[:24]
        require_plain_ancestors(target)
        return target

    def resolve(self, reference: str, integration_id: str) -> Path:
        return self.resolve_runtime(reference, integration_id)[0]

    def resolve_runtime(self, reference: str, integration_id: str) -> tuple[Path, SDKRuntimePlan]:
        if integration_id == "chatapplefoundationmodels" and (
            sys.platform != "darwin" or platform.machine().lower() not in {"arm64", "aarch64"}
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Apple Foundation Models requires macOS 26+ on Apple Silicon.",
                503,
            )
        root = self.directory(reference)
        manifest = root / "manifest.json"
        require_plain_ancestors(manifest)
        try:
            with manifest.open("rb") as stream:
                data = stream.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                raise ValueError("Manifest exceeds its limit.")
            plan = SDKRuntimePlan.model_validate_json(data)
        except FileNotFoundError as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The configured provider SDK is missing on this service host. "
                "Install the matching SDK and retry.",
                503,
                details={
                    "reason": "sdk_runtime_not_installed",
                    "integration_id": integration_id,
                    "sdk_runtime_ref": reference,
                },
            ) from error
        except (OSError, ValueError) as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The installed SDK manifest could not be verified.",
                503,
            ) from error
        if (
            plan.reference != reference
            or plan.integration_id != integration_id
            or plan.system != sys.platform
            or plan.machine.lower() != platform.machine().lower()
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "SDK runtime identity or platform does not match.",
                503,
            )
        executable = environment_python(root / "environment")
        require_plain_ancestors(executable.parent)
        if not executable.is_file():
            raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "SDK Python is unavailable.", 503)
        return executable, plan

    async def install(
        self,
        plan: SDKRuntimePlan,
        limits: InstallationSettings,
        *,
        output: OutputSink | None = None,
        proxy: str | None = None,
        wheelhouse: Path | None = None,
    ) -> str:
        plan = SDKRuntimePlan.model_validate(plan.model_dump(mode="json"))
        if plan.system != sys.platform or plan.machine.lower() != platform.machine().lower():
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Create a lock for this platform.", 422)
        target = self.directory(plan.reference)
        await asyncio.to_thread(self.root.mkdir, parents=True, exist_ok=True)
        lock = FileLock(str(self.root / (plan.reference + ".lock")), thread_local=False)
        acquire = asyncio.create_task(asyncio.to_thread(lock.acquire, timeout=5))
        try:
            await asyncio.shield(acquire)
        except asyncio.CancelledError:
            try:
                await acquire
            finally:
                if lock.is_locked:
                    await asyncio.to_thread(lock.release)
            raise
        try:
            if (target / "manifest.json").exists():
                self.resolve(plan.reference, plan.integration_id)
                return plan.reference
            if target.exists():
                # Only incomplete, service-owned installations may be replaced.
                resolved = target.resolve()
                if resolved.parent != self.root.resolve() or resolved.name not in {
                    plan.reference,
                    plan.reference[:24],
                }:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "Invalid installation path.", 403
                    )
                identity = target / "installation-id"
                require_plain_ancestors(identity)
                if resolved.name != plan.reference and (
                    not identity.is_file() or identity.read_text(encoding="ascii") != plan.reference
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The SDK cache path has another installation identity.",
                        409,
                    )
                require_plain_ancestors(target)
                await asyncio.to_thread(shutil.rmtree, target)
            await asyncio.to_thread(target.mkdir)
            await asyncio.to_thread(
                (target / "installation-id").write_text, plan.reference, encoding="ascii"
            )
            await prepare_dependency_environment(
                target / "environment",
                plan.requirements,
                limits,
                output=output,
                proxy=proxy,
                source_builds=frozenset(plan.source_builds),
                build_requirements=plan.build_requirements,
                wheelhouse=wheelhouse,
            )

            async def discard(stream: StreamName, data: bytes) -> None:
                pass

            probe_home = target / "probe-home"
            await asyncio.to_thread(probe_home.mkdir)
            probe = await NativeExecutor().run(
                [
                    str(environment_python(target / "environment")),
                    "-I",
                    "-c",
                    "import sys; sys.path.insert(0, sys.argv[1]); "
                    "from sdk_worker_models import native_class; "
                    "model = native_class(sys.argv[2]); "
                    "assert callable(model.astream); assert callable(model.bind_tools)",
                    str(Path(__file__).parent),
                    plan.integration_id,
                ],
                target,
                discard,
                timeout_seconds=30,
                max_output_bytes=256 * 1024,
                env=worker_environment(probe_home, plan),
            )
            if probe.exit_code != 0 or probe.reason != "completed":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "SDK import check failed.", 503
                )
            payload = json.dumps(plan.model_dump(mode="json"), indent=2).encode()

            def publish() -> None:
                pending = target / "manifest.pending"
                with pending.open("wb") as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(pending, target / "manifest.json")

            await asyncio.to_thread(publish)
            return plan.reference
        finally:
            await asyncio.to_thread(lock.release)
