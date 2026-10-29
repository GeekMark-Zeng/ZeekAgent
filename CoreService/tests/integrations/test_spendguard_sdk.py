"""Validate installed native guard behavior independently from external sidecar acceptance."""

import json
import subprocess
from pathlib import Path

import pytest

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
)

pytestmark = pytest.mark.parametrize("common_sdk", ["spendguardchatmodel"], indirect=True)


@pytest.mark.parametrize("mode", ["success", "unknown", "error", "degrade"])
def test_spendguard_native_lifecycle_preserves_claims_cleanup_and_tool_binding(common_sdk, mode):
    root, identifier, reference = common_sdk
    executable = SDKEnvironments(root).resolve(reference, identifier)
    script = Path(__file__).parents[1] / "support/spendguard_probe.py"
    process = subprocess.run(
        [str(executable), str(script), mode], capture_output=True, text=True, timeout=30, check=True
    )
    result = json.loads(process.stdout)
    events = result["events"]
    assert events[0]["event"] == "connect" and events[-1]["event"] == "close"
    assert next(e for e in events if e["event"] == "pre")["claim"] == "37"
    if mode == "degrade":
        assert result["error"] == "ModelPermissionDeniedError"
        assert not any(e["event"] == "delegate" for e in events)
        assert any(e["event"] == "apply_failed" for e in events)
    else:
        delegated = next(e for e in events if e["event"] == "delegate")
        assert (
            delegated["target"] == "inner"
            and delegated["options"]["tools"][0]["function"]["name"] == "test"
        )
        post = next(e for e in events if e["event"] == "post")
        if mode == "error":
            assert result["error"] == "RuntimeError" and post["outcome"] == "FAILURE"
        else:
            assert result["text"] == "Hello" and post["outcome"] == "SUCCESS"
            assert post["estimated"] == ("37" if mode == "unknown" else "5")
            assert (result["usage"] is None) == (mode == "unknown")
