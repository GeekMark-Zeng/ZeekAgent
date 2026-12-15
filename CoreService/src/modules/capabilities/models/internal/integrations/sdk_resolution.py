"""Resolve audited SDK version constraints on the actual host using pip's public report."""

import asyncio
import json
import os
import platform
import shutil
import sys
import tempfile
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from anyio import CancelScope
from packaging.utils import canonicalize_name
from packaging.version import Version

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import (
    InstallationSettings,
    PackageRequirement,
    PluginRequirements,
)
from zeekagent.modules.capabilities.files.api.package_installation import (
    environment_python,
    prepare_dependency_environment,
    require_plain_ancestors,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKRuntimePlan,
    worker_environment,
)
from zeekagent.modules.capabilities.processes.api.native_process import (
    NativeExecutor,
    OutputSink,
    StreamName,
)
from zeekagent.sdk_catalog import SDK_ADAPTERS, SDK_PINNED_DEPENDENCIES


def reviewed_sources(identifier: str) -> SDKRuntimePlan | None:
    """Retain explicitly audited source-build exceptions when resolving a current wheel plan."""
    if identifier not in SDK_ADAPTERS:
        raise ValueError("Unknown SDK integration.")
    source = files("zeekagent").joinpath(
        f"data/sdk-runtime-locks/{identifier}-{sys.platform}-{platform.machine().lower()}.json"
    )
    if not source.is_file():
        return None
    plan = SDKRuntimePlan.model_validate_json(source.read_bytes())
    return plan if plan.source_builds else None


def plan_from_report(seed: SDKRuntimePlan | str, report: Any) -> SDKRuntimePlan:
    """Convert a current-host pip report into the existing immutable hash-plan format."""
    try:
        environment = report["environment"]
        if report["version"] != "1" or any(
            environment.get(key) != value
            for key, value in {
                "sys_platform": sys.platform,
                "platform_machine": platform.machine(),
                "python_version": "3.12",
                "implementation_name": "cpython",
            }.items()
        ):
            raise ValueError("The resolver report version or host does not match.")
        packages = []
        current = isinstance(seed, str)
        identifier = seed if isinstance(seed, str) else seed.integration_id
        source_plan = reviewed_sources(seed) if isinstance(seed, str) else seed
        sources = source_plan.source_builds if source_plan else []
        pinned: dict[str, str] = (
            {}
            if isinstance(seed, str)
            else {canonicalize_name(p.name): p.version for p in seed.requirements.packages}
        )
        if current and source_plan:
            pinned.update(
                {p.name: p.version for p in source_plan.requirements.packages if p.name in sources}
            )
        for item in report["install"]:
            info, metadata = item["download_info"], item["metadata"]
            url = urlsplit(info["url"])
            filename = unquote(url.path.rsplit("/", 1)[-1])
            package = PackageRequirement(
                name=canonicalize_name(metadata["name"]),
                version=metadata["version"],
                sha256=[info["archive_info"]["hashes"]["sha256"]],
            )
            source = package.name in sources
            prefixes = (package.name.replace("-", "_"), package.name)
            source_filename = any(
                filename.lower() == f"{prefix}-{package.version.lower()}{suffix}"
                for prefix in prefixes
                for suffix in (".tar.gz", ".zip")
            )
            if (
                current
                and (
                    Version(package.version).is_prerelease or Version(package.version).is_devrelease
                )
                or item.get("is_direct") is not False
                or item.get("is_yanked", False) is not False
                or url.scheme != "https"
                or url.hostname != "files.pythonhosted.org"
                or url.username is not None
                or url.port not in {None, 443}
                or url.query
                or url.fragment
                or (not source_filename if source else not filename.endswith(".whl"))
                or not source
                and not filename.lower().startswith(
                    package.name.replace("-", "_") + "-" + package.version.lower() + "-"
                )
                or package.name in pinned
                and pinned[package.name] != package.version
            ):
                raise ValueError("The report contains an unapproved artifact or version.")
            packages.append(package)
        plan = SDKRuntimePlan(
            integration_id=identifier,
            system=sys.platform,  # type: ignore[arg-type]
            machine=platform.machine(),
            requirements=PluginRequirements(packages=sorted(packages, key=lambda p: p.name)),
            source_builds=sources,
            build_requirements=source_plan.build_requirements if source_plan else None,
        )
        expected = SDK_ADAPTERS[identifier] if isinstance(seed, str) else seed.adapter
        if plan.adapter != expected:
            raise ValueError("Resolution changed the selected SDK adapter.")
        return plan
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The resolver did not produce a complete, compatible PyPI artifact hash plan.",
            503,
        ) from error


class SDKResolver:
    def __init__(self, data_dir: Path, *, executor: NativeExecutor | None = None) -> None:
        self.root = data_dir.absolute() / "provider-runtimes" / "resolution"
        self.executor = executor or NativeExecutor()

    async def resolve(
        self,
        seed: SDKRuntimePlan | str,
        limits: InstallationSettings,
        *,
        output: OutputSink | None = None,
        proxy: str | None = None,
    ) -> SDKRuntimePlan:
        if isinstance(seed, str):
            if seed not in SDK_ADAPTERS:
                raise ServiceError(ErrorCode.INVALID_REQUEST, "Unknown SDK integration.", 422)
        else:
            seed = SDKRuntimePlan.model_validate(seed.model_dump(mode="json"))
        identifier = seed if isinstance(seed, str) else seed.integration_id
        source_plan = reviewed_sources(seed) if isinstance(seed, str) else seed
        source_builds = source_plan.source_builds if source_plan else []
        build_requirements = source_plan.build_requirements if source_plan else None
        if sys.version_info[:2] != (3, 12) or sys.platform not in {"win32", "linux", "darwin"}:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Use a supported Python 3.12 host.", 503
            )
        if not isinstance(seed, str) and (
            seed.requirements.index_url != "https://pypi.org/simple"
            or (
                seed.build_requirements is not None
                and seed.build_requirements.index_url != "https://pypi.org/simple"
            )
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Automatic resolution currently uses PyPI.", 422
            )
        require_plain_ancestors(self.root)
        await asyncio.to_thread(self.root.mkdir, parents=True, exist_ok=True)
        stage = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="resolve-", dir=self.root))
        deadline = asyncio.get_running_loop().time() + limits.install_timeout_seconds
        environment = worker_environment(stage)
        environment.update(PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1")
        if sys.platform == "win32":
            # Python's Windows platform.machine() reads this non-secret OS value.
            environment["PROCESSOR_ARCHITECTURE"] = platform.machine()
        if proxy is not None:
            environment["ALL_PROXY"] = proxy

        async def discard(stream: StreamName, data: bytes) -> None:
            pass

        async def run(argv: list[str]) -> None:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise ServiceError(ErrorCode.CAPACITY_EXCEEDED, "SDK resolution timed out.", 413)
            result = await self.executor.run(
                argv,
                stage,
                output or discard,
                timeout_seconds=remaining,
                max_output_bytes=1024 * 1024,
                env=environment,
            )
            if result.reason != "completed" or result.exit_code != 0:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "SDK resolution failed; check compatible wheels and index availability.",
                    503,
                )

        try:
            venv = stage / "environment"
            if build_requirements is not None:
                await prepare_dependency_environment(
                    venv, build_requirements, limits, output=output, proxy=proxy
                )
                environment["SOURCE_DATE_EPOCH"] = "315532800"
            else:
                await run([sys.executable, "-I", "-m", "venv", "--without-pip", str(venv)])
            constraints = stage / "constraints.txt"
            constrained = [] if isinstance(seed, str) else list(seed.requirements.packages)
            if isinstance(seed, str) and source_plan:
                constrained = [
                    p for p in source_plan.requirements.packages if p.name in source_builds
                ]
                if build_requirements is not None:
                    constrained.extend(build_requirements.packages)
            await asyncio.to_thread(
                constraints.write_text,
                "".join(f"{p.name}=={p.version}\n" for p in constrained),
                encoding="utf-8",
            )
            report = stage / "report.json"
            root = (SDK_ADAPTERS[identifier] if isinstance(seed, str) else seed.adapter)[0]
            version = (
                None
                if isinstance(seed, str)
                else next(
                    p.version
                    for p in seed.requirements.packages
                    if canonicalize_name(p.name) == root
                )
            )
            await run(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "pip",
                    "--python",
                    str(environment_python(venv)),
                    "install",
                    "--isolated",
                    "--no-input",
                    "--disable-pip-version-check",
                    "--no-cache-dir",
                    "--only-binary=:all:",
                    *(
                        [
                            "--no-binary=" + ",".join(source_builds),
                            "--no-build-isolation",
                            "--check-build-dependencies",
                        ]
                        if source_builds
                        else []
                    ),
                    "--dry-run",
                    "--ignore-installed",
                    "--index-url",
                    "https://pypi.org/simple",
                    "--report",
                    str(report),
                    "-c",
                    str(constraints),
                    root if isinstance(seed, str) else f"{root}=={version}",
                    *(["langchain-anthropic"] if identifier == "synthorai" else []),
                    *[
                        f"{package}=={required}"
                        for package, required in SDK_PINNED_DEPENDENCIES.get(identifier, {}).items()
                    ],
                ]
            )

            def read_report() -> Any:
                require_plain_ancestors(report)
                with report.open("rb") as stream:
                    data = stream.read(limits.max_file_bytes + 1)
                if len(data) > limits.max_file_bytes:
                    raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "SDK report is too large.", 413)
                return json.loads(data)

            return plan_from_report(seed, await asyncio.to_thread(read_report))
        finally:
            # The process executor waits for tree termination before returning cancellation.
            def cleanup() -> None:
                require_plain_ancestors(stage)
                if stage.resolve().parent != self.root.resolve():
                    raise ServiceError(ErrorCode.PERMISSION_DENIED, "Invalid resolver stage.", 403)
                shutil.rmtree(stage)

            with CancelScope(shield=True):
                await asyncio.to_thread(cleanup)
