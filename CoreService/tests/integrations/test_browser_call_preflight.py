"""Reject malformed action arguments before preparing a snapshot or browser runtime."""

import json

import pytest

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import browser_arguments
from zeekagent.modules.capabilities.browser.internal.integrations import browser_sdk_runtime


@pytest.mark.parametrize(
    ("tool", "arguments", "field"),
    [
        ("browser_evaluate", {"function": "() => 1", "expected": 1}, "Declared fields"),
        ("browser_press_key", {"keys": ["Enter"]}, "key"),
        ("browser_resize", {"width": "390", "height": 844}, "width"),
        ("browser_press_keys", {"keys": []}, "keys"),
        ("browser_press_keys", {"keys": "ArrowRight"}, "keys"),
    ],
)
def test_invalid_later_action_reports_its_path_before_runtime_preparation(
    monkeypatch, tool, arguments, field
):
    prepared = []
    monkeypatch.setattr(browser_sdk_runtime, "runtime_fingerprint", prepared.append)
    monkeypatch.setattr(browser_sdk_runtime, "node_executable", lambda: "unused-node")
    scenario = {
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "calls": [
            {"tool": "browser_snapshot", "arguments": {}},
            {"tool": tool, "arguments": arguments},
        ],
    }
    with pytest.raises(ServiceError) as failure:
        browser_arguments(json.dumps(scenario))
    assert failure.value.code == ErrorCode.INVALID_REQUEST
    assert "calls[1].arguments" in failure.value.message
    assert field in failure.value.message
    assert "No browser action" in failure.value.message
    assert prepared == []


def test_valid_explicit_expected_value_is_forwarded_without_rewriting_the_scenario(monkeypatch):
    prepared = []
    monkeypatch.setattr(browser_sdk_runtime, "runtime_fingerprint", prepared.append)
    monkeypatch.setattr(browser_sdk_runtime, "node_executable", lambda: "test-node")
    serialized = json.dumps(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {
                    "tool": "browser_verify_expression",
                    "arguments": {
                        "function": "() => ({title:document.title})",
                        "expected": {"title": "Required title"},
                    },
                }
            ],
        }
    )
    argv = browser_arguments(serialized)
    assert argv[0] == "test-node"
    assert argv[-1] == serialized
    assert prepared == ["webview2"]
