"""Browser scenarios preserve normal permissions, immutable receipts and replay identity."""

import json
import re
import sys

import pytest
from pydantic import ValidationError

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.domain.browser_tools import ALLOWED_TOOLS, BrowserScenario
from zeekagent.security.tool_validation import tool_validation_message


def test_browser_wrong_call_envelope_returns_a_complete_valid_example():
    with pytest.raises(ValidationError) as failure:
        BrowserScenario.model_validate(
            {
                "entry_path": "game/index.html",
                "input_paths": ["game"],
                "calls": [{"name": "browser_click", "target": "button#start"}],
            }
        )
    feedback = tool_validation_message(failure.value)
    assert '"tool":"browser_click","arguments":{"target":"button#start"}' in feedback
    assert "No action" in feedback


def test_browser_missing_action_identifies_the_field_and_expression_choices():
    with pytest.raises(ValidationError) as failure:
        BrowserScenario.model_validate(
            {
                "entry_path": "game/index.html",
                "input_paths": ["game"],
                "calls": [{"arguments": {"function": "() => document.title"}}],
            }
        )
    feedback = tool_validation_message(failure.value)
    assert "calls.0" in feedback
    assert "Missing required field tool" in feedback
    assert "browser_evaluate" in feedback
    assert "browser_verify_expression" in feedback
    assert "No action" in feedback


def test_retired_engine_is_readable_in_receipts_but_not_admitted_to_new_scenarios():
    from zeekagent.domain.browser_tools import RecordedBrowserScenario

    recorded = {"engine": "webview2", "entry_path": "index.html", "input_paths": ["index.html"]}
    assert RecordedBrowserScenario.model_validate(recorded).engine == "webview2"
    with pytest.raises(ValidationError):
        BrowserScenario.model_validate(recorded)
    assert BrowserScenario(entry_path="index.html", input_paths=["index.html"]).engine == "chromium"


def test_unknown_browser_action_feedback_suggests_only_a_few_admitted_names():
    with pytest.raises(ValidationError) as failure:
        BrowserScenario.model_validate(
            {
                "entry_path": "game/index.html",
                "input_paths": ["game"],
                "calls": [{"tool": "browser_pres_key", "arguments": {"key": "Enter"}}],
            }
        )
    feedback = tool_validation_message(failure.value)
    suggestions = set(re.findall(r"browser_[a-z_]+", feedback))
    assert "browser_press_key" in suggestions
    assert 1 <= len(suggestions) <= 3
    assert suggestions <= ALLOWED_TOOLS
    assert "No action" in feedback


def test_unknown_browser_action_without_a_close_match_does_not_dump_the_catalog():
    with pytest.raises(ValidationError) as failure:
        BrowserScenario.model_validate(
            {
                "entry_path": "game/index.html",
                "input_paths": ["game"],
                "calls": [{"tool": "browser_" + "z" * 80, "arguments": {}}],
            }
        )
    feedback = tool_validation_message(failure.value)
    assert "run_browser" in feedback
    assert not any(name in feedback for name in ALLOWED_TOOLS)
    assert "No action" in feedback


def test_browser_misplaced_expected_names_the_correct_argument_without_echoing_its_value():
    with pytest.raises(ValidationError) as failure:
        BrowserScenario.model_validate(
            {
                "entry_path": "game/index.html",
                "input_paths": ["game"],
                "calls": [
                    {
                        "tool": "browser_verify_expression",
                        "arguments": {"function": "() => document.title"},
                        "expected": "Private fixture title",
                    }
                ],
            }
        )
    feedback = tool_validation_message(failure.value)
    assert "calls.0" in feedback
    assert "arguments.expected" in feedback
    assert "Private fixture title" not in feedback
    assert "No action" in feedback


def test_browser_path_mismatch_identifies_input_field_and_shared_workspace_root():
    with pytest.raises(ValidationError) as failure:
        BrowserScenario.model_validate(
            {"entry_path": "index.html", "input_paths": ["game/index.html", "game/styles.css"]}
        )
    (error,) = failure.value.errors(include_input=False)
    assert error["loc"] == ("input_paths",)
    assert "workspace-root-relative" in error["msg"]
    assert "game/index.html" in error["msg"]
    assert 'input_paths=["game"]' in error["msg"]


@pytest.mark.parametrize("scale", [None, "device"])
def test_browser_screenshot_applies_only_the_official_missing_scale_default(scale):
    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {
                    "tool": "browser_take_screenshot",
                    "arguments": {
                        "type": "png",
                        **({"scale": scale} if scale is not None else {}),
                    },
                }
            ],
        }
    )
    assert scenario.calls[0].arguments["scale"] == (scale or "css")
    assert scenario.calls[0].arguments["type"] == "png"


@pytest.mark.parametrize(
    "filename", ["../outside.png", "C:/private.png", "sub/page.png", "CON.png"]
)
def test_browser_output_filename_cannot_choose_a_host_or_snapshot_path(filename):
    with pytest.raises(ValidationError, match="filename"):
        BrowserScenario.model_validate(
            {
                "entry_path": "index.html",
                "input_paths": ["index.html"],
                "calls": [{"tool": "browser_take_screenshot", "arguments": {"filename": filename}}],
            }
        )


@pytest.mark.parametrize(
    "patch",
    [
        {"entry_path": "../private.html"},
        {"entry_path": "C:/secret.html"},
        {"input_paths": []},
        {"entry_path": "other/index.html"},
        {"timeout_seconds": 601},
        {"network_targets": ["example.com"]},
        {"sandbox_permissions": "require_escalated"},
        {"calls": [{"tool": "browser_run_code_unsafe", "arguments": {}}]},
        {"calls": [{"tool": "browser_file_upload", "arguments": {}}]},
        {"calls": [{"tool": "browser_open_new_tab", "arguments": {}}]},
        {"calls": [{"tool": "browser_navigate", "arguments": {"url": "https://example.com"}}]},
        {"calls": [{"tool": "browser_navigate", "arguments": {"url": "file:///C:/secret.txt"}}]},
        {
            "calls": [
                {
                    "tool": "browser_navigate",
                    "arguments": {"url": "https://preview.zeek.invalid/other.html"},
                }
            ]
        },
    ],
)
def test_browser_request_cannot_expand_snapshot_or_execution_authority(patch):
    with pytest.raises(ValidationError):
        BrowserScenario.model_validate(
            {"entry_path": "game/index.html", "input_paths": ["game"], **patch}
        )


@pytest.mark.parametrize("exit_code", [0, 1])
@pytest.mark.parametrize("assertions", [False, True])
@pytest.mark.parametrize("engine", ["webkit", "chromium"])
async def test_browser_replay_returns_saved_receipt_without_repeating_sdk(
    execution, tmp_path, monkeypatch, exit_code, assertions, engine
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.browser_tools as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    count = 0
    parents = []
    report = {
        "backend": "playwright_sdk",
        "assertions": int(assertions),
        "error": "The browser target is ambiguous." if exit_code else "",
        "steps": [
            {
                "tool": "browser_verify_text_visible",
                "requirement": "Saved state returns",
                "status": "success",
                "text": "Verified saved state",
                "snapshots": [
                    {"artifact_id": "tree", "text": "- button\n" * 800, "complete": True}
                ],
            }
        ],
    }

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            assert kwargs["read_only"] is True
            assert tmp_path / "project" in kwargs["denied_paths"]

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, **kwargs):
            nonlocal count
            count += 1
            data = json.dumps(report).encode()
            await sink("stdout", data)
            return ProcessResult(exit_code, "completed", data, b"")

    class DesktopExecutor(Executor):
        def __init__(self, root, host, owner, publish, application):
            assert host is driver.processes.browser_host
            assert application is None
            self.root = root

    monkeypatch.setattr(module, "BrowserSdkExecutor", Executor)
    monkeypatch.setattr(module, "DesktopBrowserExecutor", DesktopExecutor)
    monkeypatch.setattr(driver.processes.browser_host, "available", lambda: "sha256:" + "a" * 64)
    # Receipt replay uses a deterministic executor, not an installed browser runtime.
    monkeypatch.setattr(
        module, "browser_arguments", lambda scenario: [sys.executable, __file__, scenario]
    )
    original = module.BrowserValidation.execute

    async def replay(self, *args, **kwargs):
        parents.append(self.tools)
        first = await original(self, *args, **kwargs)
        assert first == await original(self, *args, **kwargs)
        return first

    monkeypatch.setattr(module.BrowserValidation, "execute", replay)
    requests = install_transport(
        execution,
        [
            (
                "run_browser",
                {
                    "engine": engine,
                    "entry_path": "file.txt",
                    "input_paths": ["file.txt"],
                    "calls": [
                        {
                            "tool": "browser_verify_text_visible"
                            if assertions
                            else "browser_snapshot",
                            "arguments": {"text": "copy content"} if assertions else {},
                        },
                    ],
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("browser-replay"))
    assert (await runs.get(run.id)).status == "succeeded", requests[-1]
    assert count == 1
    (operation,) = await effect_rows(runs, run.id)
    assert operation["normalized_action"]["validation_backend"] == "playwright_sdk"
    assert (
        operation["normalized_action"]["before_snapshot_id"]
        == operation["normalized_action"]["after_snapshot_id"]
    )
    assert operation["result"]["exit_code"] == exit_code
    from tests.runtime.test_file_tools import messages

    history = await messages(runs, session)
    block = next(
        block
        for item in history
        for block in item["content_blocks"]
        if block["type"] == "tool_result" and block["tool_name"] == "run_browser"
    )
    preview = json.loads(block["text"])
    assert isinstance(preview, dict)
    assert preview["exit_code"] == exit_code
    assert preview["process_id"]
    if exit_code:
        assert preview["browser_error"] == "The browser target is ambiguous."
    else:
        assert "browser_error" not in preview
    assert block["data"]["status"] == ("success" if exit_code == 0 else "error")
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime.mcp_content import (
        McpResultLoader,
    )

    restored = await McpResultLoader(driver.processes.artifacts)(block["artifact_id"])
    assert restored.status == ("success" if exit_code == 0 else "error")
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
        PipelineSnapshots,
    )
    from zeekagent.adapters.engines.langgraph.verification.verification_reuse import (
        reusable_processes,
    )

    parent = parents[0]
    offered = await reusable_processes(parent, await PipelineSnapshots(parent).capture())
    if exit_code == 0:
        candidate = offered[preview["process_id"]]
        assert candidate["browser"]["steps"][0]["text"] == "Verified saved state"
        assert candidate["browser"]["steps"][0]["requirement"] == "Saved state returns"
        assert candidate["browser"]["steps"][0]["snapshots"][0]["text"] == "- button\n" * 800
        assert "stdout" not in candidate and candidate["stdout_artifact_id"]
        from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
            validate_receipts,
        )
        from zeekagent.domain.verification import VerificationCheck, VerificationReport

        checked, _ = await validate_receipts(
            runs.database,
            VerificationReport(
                status="passed",
                summary="Observed browser evidence.",
                findings=[],
                affected_paths=[],
                dependency_paths=["file.txt"],
                process_ids=[preview["process_id"]],
            ),
            VerificationCheck(
                name="browser",
                stage="test",
                instructions="Verify the page behavior.",
                requires_process=True,
            ),
            run_id=run.id,
            generation=run.generation,
            invocation_id=operation["invocation_id"],
            expected_snapshot_digest=operation["normalized_action"]["snapshot_digest"],
        )
        assert checked.status == ("passed" if assertions else "blocked")
        if not assertions:
            assert "Browser observations alone" in checked.summary
        if engine == "chromium":
            monkeypatch.setattr(
                driver.processes.browser_host, "available", lambda: "sha256:" + "b" * 64
            )
            assert await reusable_processes(parent, await PipelineSnapshots(parent).capture()) == {}

            def disconnected():
                raise OSError("The paired browser host is unavailable.")

            monkeypatch.setattr(driver.processes.browser_host, "available", disconnected)
            assert await reusable_processes(parent, await PipelineSnapshots(parent).capture()) == {}
            monkeypatch.setattr(
                driver.processes.browser_host, "available", lambda: "sha256:" + "a" * 64
            )
            (parent.files.root / "file.txt").write_text("Changed browser input.")
            assert await reusable_processes(parent, await PipelineSnapshots(parent).capture()) == {}


def test_browser_scenario_still_rejects_unbounded_action_batches():
    with pytest.raises(ValidationError, match="128"):
        BrowserScenario.model_validate(
            {
                "entry_path": "index.html",
                "input_paths": ["index.html"],
                "calls": [
                    {"tool": "browser_press_key", "arguments": {"key": "K"}} for _ in range(129)
                ],
            }
        )


def test_key_sequences_retain_the_expanded_action_limit():
    request = {
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "calls": [{"tool": "browser_press_keys", "arguments": {"keys": ["ArrowRight"] * 128}}],
    }
    assert len(BrowserScenario.model_validate(request).calls) == 1
    request["calls"].append({"tool": "browser_snapshot", "arguments": {}})
    with pytest.raises(ValidationError, match="128"):
        BrowserScenario.model_validate(request)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")
async def test_missing_entry_in_a_directory_scope_rejects_before_browser_preparation(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.browser_tools as module
    from tests.runtime.test_file_tools import messages

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    prepared = []

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            prepared.append(root)
            raise AssertionError("A missing entry must not prepare a browser.")

    monkeypatch.setattr(module, "BrowserSdkExecutor", Executor)
    monkeypatch.setattr(
        module, "browser_arguments", lambda scenario: [sys.executable, __file__, scenario]
    )
    install_transport(
        execution,
        [("run_browser", {"entry_path": "index.html", "input_paths": ["."], "calls": []})],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("missing-browser-entry"))
    assert prepared == []
    assert await effect_rows(runs, run.id) == []
    history = await messages(runs, session)
    result = next(
        block
        for item in history
        for block in item["content_blocks"]
        if block["type"] == "tool_result" and block["tool_name"] == "run_browser"
    )
    assert result["data"]["status"] == "error"
    assert "index.html" in result["text"]
    assert "fixed input snapshot" in result["text"]
    assert "No browser process" in result["text"]
