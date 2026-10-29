"""Explicit source locks build locally without fetching unpinned build dependencies."""

import asyncio
import functools
import hashlib
import io
import tarfile
import threading
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tests.integrations.test_sdk_environments import runtime_plan
from tests.integrations.test_sdk_resolution import report
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings, PluginRequirements
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKRuntimePlan,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import (
    plan_from_report,
)
from zeekagent.modules.capabilities.processes.internal.integrations.package_installation import (
    environment_python,
    prepare_dependency_environment,
)


@contextmanager
def source_index(root, *, extra_build_dependency=False):
    artifact = root / "artifacts/zeek_source_probe-1.0.tar.gz"
    artifact.parent.mkdir(parents=True)
    backend = """import os, zipfile
def get_requires_for_build_wheel(config_settings=None):
    return BUILD_REQUIREMENTS
def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    if BUILD_REQUIREMENTS:
        import zeek_unlocked_build_tool
    assert os.environ['SOURCE_DATE_EPOCH'] == '315532800'
    name='zeek_source_probe-1.0-py3-none-any.whl'
    with zipfile.ZipFile(os.path.join(wheel_directory,name),'w') as archive:
        archive.writestr('zeek_source_probe.py','VALUE = "source-built"')
        archive.writestr('zeek_source_probe-1.0.dist-info/METADATA',
            'Metadata-Version: 2.1\\nName: zeek-source-probe\\nVersion: 1.0\\n')
        archive.writestr('zeek_source_probe-1.0.dist-info/WHEEL',
            'Wheel-Version: 1.0\\nGenerator: source-probe\\n'
            'Root-Is-Purelib: true\\nTag: py3-none-any\\n')
        archive.writestr('zeek_source_probe-1.0.dist-info/RECORD','')
    return name
""".replace(
        "BUILD_REQUIREMENTS",
        repr(["zeek-unlocked-build-tool==1"] if extra_build_dependency else []),
    )
    files = {
        "pyproject.toml": (
            '[build-system]\nrequires=[]\nbuild-backend="backend"\nbackend-path=["."]\n'
        ),
        "backend.py": backend,
    }
    with tarfile.open(artifact, "w:gz") as archive:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo("zeek_source_probe-1.0/" + name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    index = root / "simple/zeek-source-probe"
    index.mkdir(parents=True)
    (index / "index.html").write_text(
        f'<a href="/artifacts/{artifact.name}">{artifact.name}</a>', encoding="utf-8"
    )
    requested = []

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            requested.append(self.path)
            super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield (
            PluginRequirements.model_validate(
                {
                    "index_url": f"http://127.0.0.1:{server.server_port}/simple",
                    "packages": [
                        {
                            "name": "zeek-source-probe",
                            "version": "1.0",
                            "sha256": [hashlib.sha256(artifact.read_bytes()).hexdigest()],
                        }
                    ],
                }
            ),
            requested,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def test_explicit_hash_locked_source_build_installs_real_package(tmp_path):
    target = tmp_path / "environment"
    with source_index(tmp_path / "index") as (requirements, requested):
        await prepare_dependency_environment(
            target,
            requirements,
            InstallationSettings(install_timeout_seconds=60),
            source_builds=frozenset({"zeek-source-probe"}),
            build_requirements=PluginRequirements(),
        )
    process = await asyncio.create_subprocess_exec(
        str(environment_python(target)),
        "-I",
        "-c",
        "import zeek_source_probe; print(zeek_source_probe.VALUE)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), 15)
    assert process.returncode == 0, stderr.decode()
    assert stdout.strip() == b"source-built"
    assert (target / "zeek-requirements.lock").is_file()


@pytest.mark.parametrize("failure", ["not-approved", "wrong-hash", "unlocked-build-dependency"])
async def test_source_build_refuses_missing_approval_bad_hash_or_unlocked_dependencies(
    tmp_path, failure
):
    with source_index(
        tmp_path / "index", extra_build_dependency=failure == "unlocked-build-dependency"
    ) as (requirements, requested):
        if failure == "wrong-hash":
            requirements.packages[0].sha256 = ["0" * 64]
        kwargs = (
            {}
            if failure == "not-approved"
            else {
                "source_builds": frozenset({"zeek-source-probe"}),
                "build_requirements": PluginRequirements(),
            }
        )
        with pytest.raises(ServiceError) as error:
            await prepare_dependency_environment(
                tmp_path / "environment",
                requirements,
                InstallationSettings(install_timeout_seconds=60),
                **kwargs,
            )
        assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
        assert not any("zeek-unlocked-build-tool" in path for path in requested)


def test_source_plan_preserves_explicit_source_identity_and_build_lock():
    seed = runtime_plan().model_dump(mode="json")
    seed.update(
        schema_version="1.1",
        source_builds=["langchain-deepseek"],
        build_requirements={"packages": []},
    )
    seed = SDKRuntimePlan.model_validate(seed)
    value = report()
    value["install"][0]["download_info"]["url"] = (
        "https://files.pythonhosted.org/packages/langchain_deepseek-1.1.0.tar.gz"
    )
    resolved = plan_from_report(seed, value)
    assert resolved.schema_version == "1.1" and resolved.source_builds == ["langchain-deepseek"]
    assert resolved.requirements.packages[0].sha256 == ["a" * 64]
    assert resolved.build_requirements is not None
    assert "source_builds" not in runtime_plan().model_dump(mode="json")


def test_source_build_lock_is_required_and_does_not_change_legacy_plan_identity():
    original = runtime_plan()
    original_reference = original.reference
    value = original.model_dump(mode="json")
    value["source_builds"] = ["langchain-deepseek"]
    with pytest.raises(ValueError, match="build dependency lock"):
        SDKRuntimePlan.model_validate(value)
    assert (
        SDKRuntimePlan.model_validate_json(original.model_dump_json()).reference
        == original_reference
    )
