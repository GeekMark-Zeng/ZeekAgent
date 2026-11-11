"""Entry transport is explicit, bounded and preserved in immutable browser recipes."""

import pytest
from pydantic import ValidationError

from zeekagent.domain.browser_tools import BrowserScenario


def test_upload_selects_prior_download_bytes_without_accepting_a_host_file():
    from zeekagent.domain.errors import ServiceError
    from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import browser_arguments

    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {"tool": "browser_download", "arguments": {"target": "#export"}},
                {"tool": "browser_upload", "arguments": {"target": "#import", "download_step": 0}},
            ],
        }
    )
    assert browser_arguments(scenario.model_dump_json())[-1] == scenario.model_dump_json()
    scenario.calls[1].arguments["path"] = "C:/Users/Public/private.json"
    with pytest.raises(ServiceError):
        browser_arguments(scenario.model_dump_json())


@pytest.mark.parametrize("source", [-1, 0, True])
def test_upload_cannot_reference_an_uncompleted_or_invalid_step(source):
    with pytest.raises(ValidationError, match="earlier browser_download"):
        BrowserScenario.model_validate(
            {
                "entry_path": "index.html",
                "input_paths": ["index.html"],
                "calls": [
                    {
                        "tool": "browser_upload",
                        "arguments": {"target": "#import", "download_step": source},
                    }
                ],
            }
        )


def test_download_captures_only_a_target_and_rejects_a_host_destination():
    from zeekagent.domain.errors import ServiceError
    from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import browser_arguments

    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [{"tool": "browser_download", "arguments": {"target": "#export"}}],
        }
    )
    assert browser_arguments(scenario.model_dump_json())[-1] == scenario.model_dump_json()
    scenario.calls[0].arguments["path"] = "C:/Users/Public/export.json"
    with pytest.raises(ServiceError):
        browser_arguments(scenario.model_dump_json())


def test_scoped_download_can_supply_one_derived_scalar_to_a_real_file_input():
    from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import browser_arguments

    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {"tool": "browser_download", "arguments": {"target": "#export"}},
                {
                    "tool": "browser_upload",
                    "arguments": {
                        "target": "#import",
                        "download_step": 0,
                        "fixture": {
                            "kind": "replace",
                            "path": ["orders", 0, "date"],
                            "value": "2024-02-30",
                        },
                    },
                },
            ],
        }
    )
    assert browser_arguments(scenario.model_dump_json())[-1] == scenario.model_dump_json()


def test_non_chromium_download_is_rejected_before_execution():
    with pytest.raises(ValidationError, match="Chromium"):
        BrowserScenario.model_validate(
            {
                "engine": "webkit",
                "entry_path": "index.html",
                "input_paths": ["index.html"],
                "calls": [{"tool": "browser_download", "arguments": {"target": "#export"}}],
            }
        )


def test_saved_json_assertion_cannot_read_an_unowned_key():
    with pytest.raises(ValidationError, match="earlier fault for that exact key"):
        BrowserScenario.model_validate(
            {
                "entry_path": "index.html",
                "input_paths": ["index.html"],
                "calls": [
                    {"tool": "browser_download", "arguments": {"target": "#export"}},
                    {
                        "tool": "browser_corrupt_saved_json",
                        "arguments": {"key": "ledger", "download_step": 0},
                    },
                    {
                        "tool": "browser_verify_saved_json",
                        "arguments": {"key": "unrelated", "state": "restored"},
                    },
                ],
            }
        )


def test_select_option_accepts_an_empty_html_option_value_without_an_empty_selection():
    from zeekagent.domain.errors import ServiceError
    from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import browser_arguments

    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {
                    "tool": "browser_select_option",
                    "arguments": {"target": "#category", "values": [""]},
                }
            ],
        }
    )
    assert browser_arguments(scenario.model_dump_json())[-1] == scenario.model_dump_json()
    scenario.calls[0].arguments["values"] = []
    with pytest.raises(ServiceError):
        browser_arguments(scenario.model_dump_json())


@pytest.mark.parametrize("mode", ["file", "http"])
def test_chromium_entry_mode_preserves_the_scoped_snapshot_and_fixed_navigation(mode):
    scenario = BrowserScenario.model_validate(
        {"entry_path": "app/index.html", "input_paths": ["app"], "entry_mode": mode}
    )
    assert scenario.model_dump()["entry_mode"] == mode
    with pytest.raises(ValidationError, match="fixed entry"):
        BrowserScenario.model_validate(
            {
                **scenario.model_dump(),
                "calls": [
                    {"tool": "browser_navigate", "arguments": {"url": "file:///C:/Windows/win.ini"}}
                ],
            }
        )


def test_non_chromium_entry_mode_is_rejected_before_execution():
    with pytest.raises(ValidationError, match="Chromium"):
        BrowserScenario.model_validate(
            {
                "entry_path": "index.html",
                "input_paths": ["index.html"],
                "engine": "webkit",
                "entry_mode": "file",
            }
        )
