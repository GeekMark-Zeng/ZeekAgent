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
from zeekagent.domain.browser_revisions import BrowserScenarioInput
from zeekagent.domain.browser_tools import BrowserScenario, RecordedBrowserScenario
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.agent.internal.runtime.browser_assertion_references import (
    ASSERTION_INDICES,
    browser_assertion_receipt,
)
from zeekagent.modules.agent.internal.runtime.validation_tools import (
    ValidationInput,
    ValidationTools,
)
from zeekagent.modules.capabilities.browser.api.browser_sdk_process import BrowserSdkExecutor
from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import (
    ASSERTION_TOOLS,
    browser_arguments,
)
from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.modules.capabilities.browser.api.snapshot_application import (
    MountedApplication,
    SnapshotApplication,
    snapshot_application_args,
)
from zeekagent.modules.execution.api.browser_evidence import project_browser_report
from zeekagent.modules.execution.api.tool_artifacts import publish_tool_artifact
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.handoff_reads import HandoffReader
from zeekagent.modules.storage.api.operation_tables import retention_pins

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


BROWSER_DESCRIPTION = (
    "Verify a local page in a fresh read-only snapshot. Default engine: paired Electron Chromium; "
    "engine='webkit' explicitly selects WebKit. External network, live workspace and host access "
    "are denied, without fallback or installation. Use entry_path='game/index.html' and exact "
    "input_paths covering every dependency; subtrees also capture unrelated files that invalidate "
    "receipts when changed. entry_mode='preview' uses isolated HTTPS; Chromium also supports "
    "actual 'file' protocol and owned loopback 'http', all from snapshot bytes. Use the "
    "documented entry; promised server commands need separate execution evidence. For a joint "
    "page/service check read the designated WSGI handoff, put its exact bytes in your snapshot, "
    "and use service={handoff_id,entry_path,mount:'/api'} with HTTP. The page calls the real "
    "isolated Python application. Use native actions and tag the final visible assertion with "
    "the assigned original outcome. Initial "
    "navigation records the actual URL. Each calls item is "
    "{tool:'browser_click',arguments:{target:'#start'},requirement:'Start'}. Up to 128 actions "
    "are prevalidated; execution stops on first error. Batch one coherent journey; calls=[] "
    "inspects the entry. Use observed unique CSS/role selectors. If search_tools is offered, "
    "query an exact name such as 'run_browser.browser_press_key' with include_schema=true. "
    "Examples: browser_fill_form {fields:[{target:'#amount',type:'textbox',value:'12.34'}]} "
    "(number/date inputs also use textbox); browser_select_option "
    "{target:'#dependent-select',labels:['Build']} selects the unique exact page label even when "
    "its value is generated in this scenario. Alternatively supply values:['known-dom-value'] "
    "when observed; choose exactly one mode. Failures report live label/value pairs. "
    "browser_tap {target:'button#start'} sends a native touch in paired Chromium. Use one "
    "visible main-document CSS target. Resize first, tap, then assert the user-visible result. "
    "A mouse click does not verify touch. "
    "browser_press_key {key:'Space',hold_ms:350} "
    "holds/releases (0..5000 ms); browser_press_keys {keys:['ArrowRight','z']} taps/releases "
    "sequentially, each counting toward 128. browser_resize {width:390,height:844} reports CSS "
    "geometry. For viewport outcomes resize before interaction. Receipt assertion_viewports "
    "groups browser_step by requested width. no_browser_resize proves neither desktop nor narrow. "
    "touch_assertions and reload_pairs point to candidate result steps, not verdicts. "
    "After rendering the required state use browser_check_viewport "
    "{width:390,height:844,no_horizontal_overflow:true}. Scrollbars can reduce the document's "
    "client width; document scroll width must fit that area. Pair this layout precondition "
    "with native behavior assertions. "
    "For relationships exposed by named controls, verify the ordered list with "
    "browser_verify_list_visible {target:'#links',item_role:'button',"
    "items:['Remove A to B','Remove B to C']}. This checks exact accessible names and count "
    "inside the container without concatenating labels or decorative separators. "
    "browser_take_screenshot {type:'png',scale:'css',filename:'narrow.png'} stores a managed "
    "artifact. Observe async transitions. Use native input, never synthetic events, to prove "
    "interaction/focus. browser_verify_expression {function:'() => document.title',expected:'Task "
    "Board'} compares strict JSON; without expected it requires boolean true. Compare small named "
    "state/expected objects to expose mismatches. Derive expectations from requirements and "
    "fixtures, not copied observations or guessed IDs/counts. Use "
    "browser_verify_element_visible/hidden {target:'#control'} to check actual CSS "
    "visibility. Exact spacing/pixels require explicit requirements. browser_evaluate accepts "
    "function only; it and screenshots record observations, not passing assertions. Copy matching "
    "receipt assertion_references into scenario.assertions. browser_step indexes submitted calls, "
    "excluding automatic navigation; requirement/status are not reference fields. Before "
    "alert/confirm, declare browser_expect_dialog {type:'confirm',message:'exact "
    "text',accept:true} (false cancels); require one matching dialog and assert the resulting "
    "state. Unexpected dialogs cancel/fail. Never replace window.confirm; Electron lacks prompt "
    "support. Chromium browser_download {target:'#export'} captures one actual owned-frame "
    "download (16 MiB, ten seconds) as an artifact with filename/MIME/bytes/SHA-256; no "
    "destination path or unsolicited downloads. Read and verify its bytes; completion alone "
    "proves no content correctness. Do not replace Blob/URL or intercept clicks as evidence of "
    "delivery. browser_upload {target:'#import-file',download_step:'only'} selects the single "
    "earlier download in a real, possibly hidden input. Both upload and corrupt_saved_json "
    "also accept its zero-based calls index, required for multiple downloads. "
    "For a negative file test add fixture:{kind:'invalid_json'} or "
    "fixture:{kind:'replace',path:['orders',0,'date'],value:'2024-02-30'} using an observed "
    "JSON field. The original export is retained unchanged. For a saved JSON localStorage "
    "ledger use browser_corrupt_saved_json {key,download_step}, reload, "
    "browser_verify_saved_json {key,state:'protected'}, native original upload, "
    "then verify_saved_json state:'restored' before and after another reload. "
    "Declare confirmation, assert import and reload. No arbitrary files or OS picker "
    "validation. Scenarios start with empty storage; browser_reload {} retains it within the "
    "scenario. browser_add_init_script {script:'JavaScript'} runs on subsequent loads: reload to "
    "apply, guarding one-time seeding against overwriting evidence. browser_navigate only accepts "
    "https://preview.zeek.invalid/ plus URL-encoded entry_path, mapped to the chosen transport. "
    "browser_drag {startTarget:'#source',endTarget:'#destination'} uses a visible target point, "
    "not semantic ordering; use browser_mouse_drag_xy for precise observed landing positions. For "
    "narrow usability, resize before navigating from entry; desktop navigation then "
    "resize/screenshot is insufficient. For persisted edits: open an existing record, "
    "browser_begin_form_edit {target:'#form'}, change all visible editable fields via native "
    "fill/type/select, submit, assert saved state, reload and reopen. Then "
    "browser_verify_form_values "
    "{target:'#form',fields:[{target:'#name',value:'Updated'},{target:'#stock',value:'9'}]} "
    "checks all values against changed native inputs. Hidden/readonly/disabled/buttons are "
    "excluded; omitted/unchanged fields fail. Equivalent number formatting is allowed. Choose "
    "different valid values; never lower expectations to match ignored edits. Inspect failures "
    "before retrying. reuse with an owned scenario_reference and replacements corrects arguments "
    "and reruns all steps on fresh inputs; retain entry/dependencies/engine/requirements. Prefer "
    "sufficient current receipts; old failures are never passes. Formal acceptance still applies. "
    "Mobile viewport is emulation; aesthetics require image understanding. Explicit user "
    "inspection pauses at a confirmed boundary and invalidates automatic evidence; preserve "
    "source and run a fresh scenario, not source repairs for that interruption."
)


class BrowserValidation(ValidationTools):
    permission_tool = "run_browser"

    def __init__(
        self, tools: "FileToolMiddleware", *, request: BrowserScenarioInput | None = None
    ) -> None:
        super().__init__(tools)
        self.browser_request = request
        self.service_source: dict[str, JsonValue] | None = None

    async def authorize(self, arguments: dict[str, Any]) -> None:
        await super().authorize(arguments)
        request = self.browser_request
        if request is None or request.service is None:
            return
        mount = request.service
        await ValidationTools(self.tools).authorize(
            {
                "program": "python",
                "argv": list(await snapshot_application_args(mount.entry_path, mount.mount)),
                "cwd": ".",
                "input_paths": request.input_paths,
            }
        )
        reader = HandoffReader(
            self.service.artifacts, self.tools.run, self.tools.observer.invocation_id
        )
        live = await reader.adopted(mount.handoff_id, include_upstream=self.service_source is None)
        if self.service_source is None:
            self.service_source = live
        elif any(self.service_source.get(key) != value for key, value in live.items()):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The adopted service version changed.", 409
            )

    def check_snapshot(self, manifest: FileManifest, arguments: dict[str, Any]) -> None:
        scenario = BrowserScenario.model_validate_json(arguments["argv"][-1])
        entry = scenario.entry_path
        if scenario.service and (
            self.service_source is None
            or not any(
                f.path == scenario.service.entry_path and f.digest == self.service_source["digest"]
                for f in manifest.files
            )
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The service entry must match the exact adopted handoff bytes.",
                409,
            )
        if not any(item.path == entry for item in manifest.files):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The browser entry '" + entry + "' is absent from the fixed input snapshot. "
                "Create the entry first or correct its exact snapshot-relative path and inputs. "
                "Use search_tools for action parameters when it is offered. "
                "No browser process was started; existing receipts and progress are preserved.",
                409,
                details={"reason": "browser_entry_unavailable", "entry_path": entry},
            )

    async def environment(self, argv: list[str]) -> str:
        original = await super().environment(argv)
        if BrowserScenario.model_validate_json(argv[-1]).engine == "chromium":
            return content_digest(
                {
                    "command_environment": original,
                    "browser_host": self.service.browser_host.available(),
                }
            )
        return original

    def executor(self, root: Path, data_dir: Path, **options: Any) -> Any:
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

        if self.browser_request is not None and self.browser_request.engine == "chromium":
            if self.tools.configuration.execution_mode != "trusted_local":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Embedded Chromium requires the admitted trusted-local desktop environment.",
                    403,
                )

            def owner() -> dict[str, Any]:
                if call is None or call.operation is None:
                    raise RuntimeError("Browser execution has no durable operation owner.")
                return {
                    "operation_id": call.operation.id,
                    "run_id": self.tools.run.id,
                    "generation": self.tools.run.generation,
                    "session_id": self.tools.run.session_id,
                    "invocation_id": self.tools.observer.invocation_id,
                }

            mount = self.browser_request.service
            application = None
            if mount:
                if not self.service_source:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The service source is unavailable.", 403
                    )

                async def authorize_service() -> None:
                    if call is None or call.operation is None:
                        raise ServiceError(
                            ErrorCode.PERMISSION_DENIED,
                            "The browser operation is unavailable.",
                            403,
                        )
                    arguments = call.operation.normalized_action.get("arguments")
                    if not isinstance(arguments, dict):
                        raise ServiceError(
                            ErrorCode.PERMISSION_DENIED, "The browser inputs are unavailable.", 403
                        )
                    await self.authorize(arguments)

                application = MountedApplication(
                    SnapshotApplication(
                        root, data_dir, mount.entry_path, mount.mount, options["denied_paths"]
                    ),
                    self.service_source,
                    authorize_service,
                )
            return DesktopBrowserExecutor(
                root, self.service.browser_host, owner, publish, application
            )
        return BrowserSdkExecutor(root, data_dir, publish=publish, **options)

    def action_details(self, arguments: dict[str, Any]) -> dict[str, JsonValue]:
        scenario = BrowserScenario.model_validate_json(arguments["argv"][-1])
        return {
            "validation_backend": "playwright_sdk",
            "browser_engine": scenario.engine,
            "browser_assertions": sum(call.tool in ASSERTION_TOOLS for call in scenario.calls),
            "browser_scenario": scenario.model_dump(mode="json"),
            **({"service_source": self.service_source} if self.service_source else {}),
            **(
                {
                    "browser_request_digest": content_digest(
                        self.browser_request.model_dump(mode="json")
                    ),
                    **(
                        {"browser_revision": self.browser_request.reuse.model_dump(mode="json")}
                        if self.browser_request.reuse is not None
                        else {}
                    ),
                }
                if self.browser_request is not None
                else {}
            ),
        }

    async def result(self, operation: Operation) -> dict[str, JsonValue]:
        result = await super().result(operation)
        scenario = RecordedBrowserScenario.model_validate(
            operation.normalized_action["browser_scenario"]
        )
        result["scenario_reference"] = {
            "process_id": result["process_id"],
            "digest": content_digest(scenario.model_dump(mode="json")),
        }
        result["scenario_call_count"] = len(scenario.calls)
        result["assertion_references"] = []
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
            result.update(
                browser_assertion_receipt(
                    str(result["process_id"]),
                    scenario.model_dump(mode="json"),
                    report,
                    completed=result.get("exit_code") == 0
                    and result.get("termination_reason") == "completed",
                )
            )
            steps = report.get("steps", [])
            if (
                isinstance(steps, list)
                and steps
                and isinstance(steps[0], dict)
                and steps[0].get("tool") == "browser_navigate"
            ):
                for index, step in enumerate(steps[1:]):
                    if (
                        isinstance(step, dict)
                        and step.get("status") == "error"
                        and index < len(scenario.calls)
                        and step.get("tool") == scenario.calls[index].tool
                    ):
                        result["failed_call_index"] = index
                        break
        # The structured browser report owns its preview; avoid duplicating the same stdout.
        result.pop("stdout", None)
        return result


async def execute_browser(tools: "FileToolMiddleware", arguments: dict[str, Any]) -> ToolMessage:
    from zeekagent.modules.agent.internal.runtime.browser_scenario_revisions import (
        resolve_browser_scenario,
    )

    browser_request = BrowserScenarioInput.model_validate(arguments)
    scenario = await resolve_browser_scenario(tools, browser_request)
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
    result = await BrowserValidation(tools, request=browser_request).execute(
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
                        "scenario_reference",
                        "scenario_call_count",
                        "assertion_references",
                        "failed_call_index",
                    )
                },
                **{
                    key: result[key]
                    for key in (*ASSERTION_INDICES, "touch_steps")
                    if key in result
                },
                **({"browser_error": browser_error} if not passed and browser_error else {}),
            }
        ),
    }
    return message
