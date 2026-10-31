"""Reuse snapshot validation and durable process receipts for controlled SDK scenarios."""

import asyncio
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from langchain_core.messages import ToolMessage
from pydantic import JsonValue
from sqlalchemy.dialects.sqlite import insert

from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.browser_tools import BrowserScenario
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.agent.internal.runtime.validation_tools import (
    ValidationInput,
    ValidationTools,
)
from zeekagent.modules.capabilities.browser.api.browser_sdk_process import BrowserSdkExecutor
from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import (
    ASSERTION_TOOLS,
    browser_arguments,
)
from zeekagent.modules.execution.api.browser_evidence import project_browser_report
from zeekagent.modules.execution.api.tool_artifacts import publish_tool_artifact
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.operation_tables import retention_pins

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


BROWSER_DESCRIPTION = (
    "Use Playwright SDK to inspect or verify a local web page in a fresh, fixed "
    "read-only snapshot. The default WebView2 renders the real page; engine='webkit' "
    "explicitly selects WebKit; no silent fallback. External network, live workspace, "
    "downloads and host access are denied. Each scenario starts with empty browser storage; "
    "use browser_reload {} inside one scenario to check persistence. "
    "The entry page is already loaded before calls; omit browser_navigate unless reopening it. "
    "Navigation URL: https://preview.zeek.invalid/ plus the URL-encoded entry_path. "
    "For pre-entry setup, browser_add_init_script {script:'page JavaScript'} registers code "
    "for subsequent loads; follow with browser_reload, then assert the real entry behavior. "
    "No host path is accepted; setup and reload are not assertions. "
    "A scenario accepts up to 128 actions, including native keyboard and mouse input. "
    "The complete batch is schema-checked before page actions. Calls run in order "
    "and stop at the first error; snapshots, screenshots and assertions are retained as "
    "managed process evidence. entry_path and input_paths both use workspace-root-relative "
    "paths: entry_path='game/index.html', input_paths=['game'] (or its exact resource files). "
    "Include all HTML/JS/CSS/assets used by that page. A successful scenario proves only "
    "its recorded checks; formal acceptance and final delivery remain runtime decisions. "
    "The execution preflight already probes browser availability. calls=[] requires an "
    "existing entry page; it inspects that page and returns admitted action schemas. "
    "Each calls item has tool, arguments, and optional requirement only. Batch meaningful "
    "interactions plus assertions to avoid model roundtrips. "
    "browser_press_key takes one key or chord, never a route string; repeat actions for moves. "
    "Use browser_click arguments {target:'button#start'}, browser_press_key {key:'Space'}, "
    "browser_resize {width:390,height:844}, browser_take_screenshot {type:'png',scale:'css'}, "
    "browser_verify_text_visible {text:'Game over'}. Exact SDK action schemas are checked. "
    "For computed layout or state, use browser_verify_expression "
    "{function:'() => document.documentElement.scrollWidth <= "
    "document.documentElement.clientWidth'}; it must return boolean true. "
    "browser_evaluate records observations only, including functions with custom throws. "
    "An optional filename is only an output name, such as narrow-360.png; the service "
    "stores it in private scratch and returns an artifact, never in the source snapshot. "
    "Use observed unique CSS or role selectors; references from other tools are not accepted. "
    "Each call may label its "
    "requirement. An observed page or screenshot alone is not a passing acceptance check. "
    "Reuse matching process receipts after unchanged inputs; mobile viewport is emulation, "
    "not physical-device proof. A text-only model cannot judge screenshot aesthetics. "
    "No user-authored SDK scripts, host fallback or package installation are needed."
)


class BrowserValidation(ValidationTools):
    permission_tool = "run_browser"

    def executor(self, root: Path, data_dir: Path, **options: Any) -> BrowserSdkExecutor:
        call = self.tools.active_call.get()
        service = self.service.artifacts

        async def publish(data: bytes, media: str, filename: str) -> dict[str, Any]:
            if call is None or call.operation is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Browser output has no owner.", 409
                )
            key = content_digest(
                {
                    "browser_operation": call.operation.id,
                    "filename": filename,
                    "data": hashlib.sha256(data).hexdigest(),
                }
            )
            result = await service.upload(
                data,
                media,
                ArtifactUploadMetadata(
                    purpose="evidence",
                    session_id=self.tools.run.session_id,
                    filename=filename,
                ),
                key,
            )
            identifier = result.body["id"]
            async with service.database.transaction() as transaction:
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="artifact",
                        target_id=identifier,
                        owner_kind="operation",
                        owner_id=call.operation.id,
                        reason="Fixed browser SDK evidence",
                    )
                    .on_conflict_do_nothing()
                )
            return {
                "artifact_id": identifier,
                "digest": result.body["digest"],
                "media_type": result.body["media_type"],
                "filename": filename,
            }

        return BrowserSdkExecutor(root, data_dir, publish=publish, **options)

    def action_details(self, arguments: dict[str, Any]) -> dict[str, JsonValue]:
        scenario = BrowserScenario.model_validate_json(arguments["argv"][-1])
        return {
            "validation_backend": "playwright_sdk",
            "browser_engine": scenario.engine,
            "browser_assertions": sum(call.tool in ASSERTION_TOOLS for call in scenario.calls),
            "browser_scenario": scenario.model_dump(mode="json"),
        }

    async def result(self, operation: Operation) -> dict[str, JsonValue]:
        result = await super().result(operation)
        artifact_id = result.get("stdout_artifact_id")
        if isinstance(artifact_id, str):
            _, data = await self.service.artifacts.content(artifact_id)
            try:
                report = json.loads(data)
            except ValueError:
                report = {
                    "error": "The browser SDK output is incomplete; inspect the process receipt."
                }
            result["browser"] = project_browser_report(report)
        # The structured browser report owns its preview; avoid duplicating the same stdout.
        result.pop("stdout", None)
        return result


async def execute_browser(tools: "FileToolMiddleware", arguments: dict[str, Any]) -> ToolMessage:
    scenario = BrowserScenario.model_validate(arguments)
    argv = await asyncio.to_thread(browser_arguments, scenario.model_dump_json())
    request = ValidationInput(
        program=argv[0],
        argv=argv[1:],
        input_paths=scenario.input_paths,
        timeout_seconds=scenario.timeout_seconds,
    )
    copy = await tools.copy()
    call = tools.active_call.get()
    if copy is None or tools.files is None or call is None:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Browser validation needs an owned workspace.", 403
        )
    result = await BrowserValidation(tools).execute(
        request.model_dump(mode="json"), copy, tools.files, call
    )
    blocks: list[Any] = [{"type": "text", "text": canonical_json(result)}]
    profile = (
        tools.configuration.model_binding.profile if tools.configuration.model_binding else None
    )
    if profile is not None and profile.vision:
        browser = result.get("browser")
        steps = browser.get("steps", []) if isinstance(browser, dict) else []
        for step in steps if isinstance(steps, list) else []:
            artifacts = step.get("artifacts", []) if isinstance(step, dict) else []
            for artifact in artifacts if isinstance(artifacts, list) else []:
                if isinstance(artifact, dict) and str(artifact.get("media_type", "")).startswith(
                    "image/"
                ):
                    if (
                        not profile.image_media_types
                        or artifact["media_type"] in profile.image_media_types
                    ):
                        blocks.append(
                            await tools.processes.artifacts.image_input(
                                str(artifact["artifact_id"]), "high"
                            )
                        )
    passed = result.get("exit_code") == 0 and result.get("termination_reason") == "completed"
    message = ToolMessage(
        content=blocks if len(blocks) > 1 else blocks[0]["text"],
        tool_call_id=call.tool_call_id,
        name="run_browser",
        status="success" if passed else "error",
    )
    assert call.operation is not None
    saved = await publish_tool_artifact(
        ArtifactService(tools.journal.database, tools.settings),
        call.operation,
        tools.run,
        message.model_dump_json().encode(),
        "application/json",
        "tool-result.json",
    )
    browser = result.get("browser")
    browser_error = browser.get("error") if isinstance(browser, dict) else None
    message.artifact = {
        "native_tool_result": True,
        "artifact_id": saved.id,
        "preview": canonical_json(
            {
                **{
                    key: result.get(key)
                    for key in (
                        "process_id",
                        "status",
                        "exit_code",
                        "termination_reason",
                        "validation_snapshot_digest",
                        "stdout_artifact_id",
                        "stderr_artifact_id",
                    )
                },
                **({"browser_error": browser_error} if not passed and browser_error else {}),
            }
        ),
    }
    return message
