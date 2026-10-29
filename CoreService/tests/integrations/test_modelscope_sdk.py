"""The audited ModelScope entry avoids unrelated local pipelines and retains support roots."""

import json
import os
from pathlib import Path

import pytest

from tests.integrations.test_sdk_resolution import ReportExecutor, report
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
    SDKRuntimePlan,
    worker_environment,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import SDKResolver
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    NativeExecutor,
)


def plan():
    return SDKRuntimePlan.model_validate_json(
        (
            Path(__file__).parents[2]
            / "src/data/sdk-runtime-locks/modelscopechatendpoint-win32-amd64.json"
        ).read_bytes()
    )


async def test_native_import_does_not_load_local_embedding_or_tensor_runtime(tmp_path):
    directory = os.environ.get("ZEEK_TEST_SDK_DATA")
    if not directory:
        pytest.skip("Set ZEEK_TEST_SDK_DATA to installed SDK test environments.")
    python = SDKEnvironments(Path(directory)).resolve(plan().reference, "modelscopechatendpoint")
    source = Path(__file__).parents[2] / "src/modules/capabilities/models/internal/integrations"
    chunks = []

    async def output(stream, data):
        chunks.append(data)

    result = await NativeExecutor().run(
        [
            str(python),
            "-I",
            "-c",
            "import sys,json;sys.path.insert(0,sys.argv[1]);"
            "from sdk_worker_models import native_class;"
            "model=native_class('modelscopechatendpoint');"
            "print(json.dumps({'module':model.__module__,'torch':'torch' in sys.modules,"
            "'pipelines':'modelscope.pipelines' in sys.modules,"
            "'embedding':'langchain_modelscope.embeddings' in sys.modules}))",
            str(source),
        ],
        tmp_path,
        output,
        timeout_seconds=30,
        max_output_bytes=32768,
        env=worker_environment(tmp_path),
    )
    assert result.exit_code == 0 and result.reason == "completed"
    assert json.loads(b"".join(chunks)) == {
        "module": "langchain_modelscope.chat_models",
        "torch": False,
        "pipelines": False,
        "embedding": False,
    }


async def test_resolver_requests_undeclared_native_support_dependencies(tmp_path, monkeypatch):
    value = report()
    value["install"] = []
    for package, version in {
        "langchain-modelscope-integration": "0.1.1",
        "langchain-community": "0.3.31",
        "langchain-openai": "0.2.14",
        "openai": "1.109.1",
    }.items():
        value["install"].append(
            {
                "is_direct": False,
                "is_yanked": False,
                "metadata": {"name": package, "version": version},
                "download_info": {
                    "url": "https://files.pythonhosted.org/packages/"
                    f"{package.replace('-', '_')}-{version}-py3-none-any.whl",
                    "archive_info": {"hashes": {"sha256": "a" * 64}},
                },
            }
        )
    monkeypatch.setattr("tests.integrations.test_sdk_resolution.report", lambda: value)
    executor = ReportExecutor()
    resolved = await SDKResolver(tmp_path, executor=executor).resolve(
        plan(), InstallationSettings()
    )
    argv = executor.calls[-1][0]
    assert {"langchain-community==0.3.31", "langchain-openai==0.2.14", "openai==1.109.1"} <= set(
        argv
    )
    assert [p.name for p in resolved.requirements.packages] == [
        "langchain-community",
        "langchain-modelscope-integration",
        "langchain-openai",
        "openai",
    ]


async def test_changed_sdk_dependency_is_rejected_before_loading_the_model(tmp_path):
    directory = os.environ.get("ZEEK_TEST_SDK_DATA")
    if not directory:
        pytest.skip("Set ZEEK_TEST_SDK_DATA to installed SDK test environments.")
    python = SDKEnvironments(Path(directory)).resolve(plan().reference, "modelscopechatendpoint")
    source = Path(__file__).parents[2] / "src/modules/capabilities/models/internal/integrations"
    chunks = []

    async def output(stream, data):
        chunks.append(data)

    script = """import sys, importlib.metadata
sys.path.insert(0, sys.argv[1])
from sdk_worker_models import native_class
original = importlib.metadata.version
importlib.metadata.version = lambda name: '99.0.0' if name == 'openai' else original(name)
try:
    native_class('modelscopechatendpoint')
except ValueError:
    assert 'langchain_modelscope' not in sys.modules
    print('blocked')
else:
    raise AssertionError('Changed native dependencies were accepted')
"""
    result = await NativeExecutor().run(
        [str(python), "-I", "-c", script, str(source)],
        tmp_path,
        output,
        timeout_seconds=30,
        max_output_bytes=32768,
        env=worker_environment(tmp_path),
    )
    assert result.exit_code == 0 and result.reason == "completed"
    assert b"".join(chunks).strip() == b"blocked"
