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
        (
            "browser_check_viewport",
            {"width": 390, "height": 844, "no_horizontal_overflow": "true"},
            "no_horizontal_overflow",
        ),
        (
            "browser_select_option",
            {"target": "#task", "labels": ["Build"], "values": ["known-value"]},
            "oneOf",
        ),
        ("browser_press_keys", {"keys": []}, "keys"),
        ("browser_press_keys", {"keys": "ArrowRight"}, "keys"),
        ("browser_press_key", {"key": "ArrowRight", "hold_ms": -1}, "hold_ms"),
        ("browser_press_key", {"key": "ArrowRight", "hold_ms": 5001}, "hold_ms"),
        ("browser_press_key", {"key": "ArrowRight", "hold_ms": "350"}, "hold_ms"),
        ("browser_press_key", {"key": "ArrowRight", "hold_ms": True}, "hold_ms"),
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


def test_observation_with_expected_points_to_assertion_without_running(monkeypatch):
    prepared = []
    monkeypatch.setattr(browser_sdk_runtime, "runtime_fingerprint", prepared.append)
    scenario = {
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "calls": [
            {
                "tool": "browser_evaluate",
                "arguments": {"function": "() => document.title", "expected": "private-title"},
            }
        ],
    }
    with pytest.raises(ServiceError) as failure:
        browser_arguments(json.dumps(scenario))
    assert failure.value.code == ErrorCode.INVALID_REQUEST
    assert "calls[0].arguments.expected" in failure.value.message
    assert "browser_verify_expression" in failure.value.message
    assert "private-title" not in failure.value.message + json.dumps(failure.value.details)
    assert not prepared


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
    assert prepared == ["chromium"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        (
            "browser_fill_form",
            {"fields": [{"target": "#amount", "type": "number", "value": "private-value"}]},
        ),
        ("browser_select_option", {"target": "#category", "value": "private-value"}),
    ],
)
def test_rejected_action_supplies_its_exact_local_contract_without_echoing_input(
    monkeypatch, tool, arguments
):
    prepared = []
    monkeypatch.setattr(browser_sdk_runtime, "runtime_fingerprint", prepared.append)
    scenario = {
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "calls": [{"tool": tool, "arguments": arguments}],
    }
    with pytest.raises(ServiceError) as failure:
        browser_arguments(json.dumps(scenario))
    schema = browser_sdk_runtime.browser_action_schema(tool)
    assert failure.value.details["argument_schema"] == schema
    assert json.dumps(schema, separators=(",", ":")) in failure.value.message
    assert "private-value" not in failure.value.message
    assert "private-value" not in json.dumps(failure.value.details)
    assert prepared == []


@pytest.mark.parametrize("outer", [None, "different-private-claim"])
def test_nested_requirement_identifies_the_call_field_without_rewriting_or_echoing_it(
    monkeypatch, outer
):
    prepared = []
    monkeypatch.setattr(browser_sdk_runtime, "runtime_fingerprint", prepared.append)
    call = {
        "tool": "browser_verify_expression",
        "arguments": {
            "function": "() => true",
            "expected": True,
            "requirement": "private-check",
        },
    }
    if outer:
        call["requirement"] = outer
    scenario = {
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "calls": [{"tool": "browser_snapshot", "arguments": {}}, call],
    }
    with pytest.raises(ServiceError) as failure:
        browser_arguments(json.dumps(scenario))
    assert failure.value.details["misplaced_field"] == "calls[1].arguments.requirement"
    assert failure.value.details["declared_field"] == "calls[1].requirement"
    assert "calls[1].requirement" in failure.value.message
    assert "private" not in failure.value.message + json.dumps(failure.value.details)
    assert not prepared


@pytest.mark.parametrize("hold_ms", [0, 350, 5000])
def test_native_key_hold_preserves_the_requested_duration(monkeypatch, hold_ms):
    prepared = []
    monkeypatch.setattr(browser_sdk_runtime, "runtime_fingerprint", prepared.append)
    monkeypatch.setattr(browser_sdk_runtime, "node_executable", lambda: "test-node")
    serialized = json.dumps(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {
                    "tool": "browser_press_key",
                    "arguments": {"key": "ArrowRight", "hold_ms": hold_ms},
                }
            ],
        }
    )
    assert browser_arguments(serialized)[-1] == serialized
    assert prepared == ["chromium"]
