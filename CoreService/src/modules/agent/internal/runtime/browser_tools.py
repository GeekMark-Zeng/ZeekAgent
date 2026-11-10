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
    browser_assertion_references,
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
from zeekagent.modules.execution.api.browser_evidence import project_browser_report
from zeekagent.modules.execution.api.tool_artifacts import publish_tool_artifact
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.operation_tables import retention_pins

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


BROWSER_DESCRIPTION = (
    "Inspect or verify a local page with Playwright SDK in a fresh read-only snapshot. "
    "Receipts include assertion_references for actually observed checks. Copy a matching "
    "reference object into scenario.assertions; browser_step indexes the submitted calls, "
    "not the output steps list, which also contains automatic navigation. Requirement and "
    "status describe the check and are not fields of the reference object. "
    "Paired Electron Chromium is the default renderer; engine='webkit' selects WebKit explicitly. "
    "External network, live workspace and host access are denied; no host fallback "
    "or installation. Use workspace-relative entry_path='game/index.html'. Prefer exact "
    "input_paths for all known page dependencies; a subtree also captures unrelated files "
    "whose changes invalidate its receipt. Never omit actual resources to preserve reuse. "
    "entry_mode defaults to preview (isolated HTTPS). For Chromium, entry_mode='file' verifies "
    "the actual file protocol using only snapshot bytes; entry_mode='http' uses an owned "
    "loopback static server. Choose the documented delivery entry. HTTP does not execute a "
    "project's server command; verify that command separately when promised. Neither mode "
    "admits arbitrary host paths or network. The initial navigation records the actual URL. "
    "Each calls item is {tool:'browser_click',arguments:{target:'button#start'},"
    "requirement:'Start'}. The whole batch (up to 128 actions) is validated before execution "
    "and stops at its first error. "
    "Batch one coherent journey with assertions. Availability was preflighted; calls=[] inspects "
    "an existing entry. When search_tools is offered for correction, query an exact "
    "'run_browser.browser_press_key' with include_schema=true to inspect one action's "
    "parameters without starting a page. Use observed unique CSS/role "
    "selectors, not references from other tools. Examples of action arguments: "
    "browser_fill_form {fields:[{target:'#amount',type:'textbox',value:'12.34'}]}; "
    "number/date text inputs also use textbox, not HTML input type names. "
    "browser_select_option {target:'#category',values:['food']} uses an array of option values. "
    "browser_press_key {key:'Space'} taps one key/chord; add hold_ms:350 (0..5000) to hold "
    "then release it for continuous gameplay input, without rewriting app state. "
    "browser_press_keys {keys:['ArrowRight','ArrowDown','z']} sends native taps in order, "
    "releasing each key, without repeating action envelopes. Every key counts toward the "
    "128-action limit. Observe asynchronous transitions between batches. "
    "browser_resize {width:390,height:844}; browser_take_screenshot {type:'png',scale:'css'}; "
    "browser_verify_text_visible {text:'Game over'}. Optional filename is a simple name such as "
    "narrow-360.png, stored as a managed artifact outside source files. "
    "Before triggering an alert/confirm, use browser_expect_dialog "
    "{type:'confirm',message:'exact observed message',accept:true} (false to cancel). "
    "It must occur once, with matching type/text; unexpected dialogs cancel and fail. "
    "Assert the real post-action state separately. Never replace window.confirm to claim "
    "confirmation coverage. Electron does not support window.prompt. "
    "For Chromium exports, browser_download {target:'#export'} clicks the observed control once "
    "and captures one real download from the owned main frame into a managed artifact "
    "(16 MiB maximum, 10-second completion wait). It returns the actual filename, media type, "
    "byte count and SHA-256. No destination path is accepted; unsolicited downloads stay denied. "
    "Read the resulting artifact to verify its contents against known data. Download completion "
    "alone is not a content assertion. Do not intercept anchor clicks or replace Blob/URL APIs "
    "and describe that as actual browser file delivery. "
    "To verify an unchanged backup roundtrip, follow the download with browser_upload "
    "{target:'#import-file',download_step:0}, naming its zero-based calls index (also returned "
    "as download_step). It selects the original downloaded bytes in the real file input, "
    "including hidden inputs, without opening an OS picker. Declare expected confirmation "
    "dialogs first and assert the actual imported state and reload. Only earlier successful "
    "downloads in this scenario can be selected; no arbitrary files, host paths or new network "
    "access are admitted. This validates web file selection, not the operating system picker. "
    "Each scenario starts with empty storage. Test persistence with browser_reload {} in the "
    "same scenario. browser_add_init_script {script:'page JavaScript'} runs on every subsequent "
    "load/reload; guard one-time fixture seeding so it does not overwrite persistence evidence. "
    "Follow with reload for pre-entry setup. browser_navigate can only reopen "
    "https://preview.zeek.invalid/ plus URL-encoded entry_path; the host maps that logical "
    "entry to the selected transport. Setup/reload prove no assertion. "
    "browser_drag {startTarget:'source selector',endTarget:'drop selector'} uses a visible "
    "point of the target, not a semantic append/before/after position. For precise insertion, "
    "use browser_mouse_drag_xy with observed viewport coordinates. Derive expected ordering "
    "from the actual landing zone, not just the destination column. "
    "Use native pointer/key actions to prove real input, focus and pointer capture; synthetic "
    "events cannot. For computed checks use browser_verify_expression with function returning "
    "boolean true, or {tool:'browser_verify_expression',arguments:{function:'() => document.title',"
    "expected:'Task Board'}} for strict JSON "
    "comparison with actual/expected failure details. For multi-condition checks return a small "
    "named state object and expected object with exactly the same keys so a mismatch identifies "
    "the failing condition. For viewport constraints return booleans derived from actual "
    "innerWidth/innerHeight rather than a guessed device width. "
    "For example, check {unlocked:true, fitsViewport:true} from the actual control state and "
    "viewport bounds. Keep diagnostic labels separate. Assert exact copy or spacing only "
    "when required; never copy the observed result into expected to make a test pass. "
    "Derive expectations from requirements "
    "and confirmed fixtures, not guessed seed IDs/counts. Inspect the failed step and actual "
    "state before repeating; fix a faulty harness premise without weakening required outcomes. "
    "Use browser_verify_element_visible/hidden {target:'button#delete-card'} for actual "
    "visibility, not guessed CSS display/visibility strings. For layout, assert alignment "
    "and overflow; exact pixel values need "
    "an explicit design requirement, not a guessed width. browser_evaluate accepts function "
    "only and records observations, as do screenshots; neither is a passing assertion. Reuse "
    "an owned scenario_reference with reuse.replacements to fix action arguments without "
    "regenerating the calls list. Keep the entry, inputs, engine and required outcomes. "
    "This reruns every step on fresh inputs; an old failure is never a pass. Reuse "
    "sufficient matching receipts for unchanged inputs; a successful scenario proves only its "
    "checks. For requested narrow-screen usability, resize before using real visible navigation "
    "from the entry. For persisted edits, open an existing record and call "
    "browser_begin_form_edit {target:'#edit-form'} to record the original field values. "
    "Then change each visible enabled field through "
    "browser_fill_form/type/select_option, submit, assert the saved state, reload and reopen "
    "the edit form. Then browser_verify_form_values {target:'#edit-form',fields:"
    "[{target:'#name',value:'Updated'},{target:'#stock',value:'9'}]} checks every editable field "
    "against its actual changed native input in that viewport. Hidden, readonly, disabled and "
    "button controls are excluded; omitted or never-changed fields fail. Number fields allow "
    "equivalent numeric formatting. Use deliberately different valid values for all editable "
    "fields; never lower expected values to match ignored edits. "
    "For navigation, use native controls "
    "from the entry page to each required view and its primary action. Desktop navigation "
    "followed by resizing and a screenshot does not prove narrow-screen reachability. "
    "All evidence is subject to formal acceptance. Mobile viewport is emulation; text-only models "
    "cannot judge screenshot aesthetics."
    " Explicit user inspection pauses at a confirmed step boundary and invalidates automatic "
    "evidence; retain source changes and run a fresh scenario when required, rather than "
    "editing code to repair the inspection interruption."
)


class BrowserValidation(ValidationTools):
    permission_tool = "run_browser"

    def __init__(
        self, tools: "FileToolMiddleware", *, request: BrowserScenarioInput | None = None
    ) -> None:
        super().__init__(tools)
        self.browser_request = request

    def check_snapshot(self, manifest: FileManifest, arguments: dict[str, Any]) -> None:
        entry = BrowserScenario.model_validate_json(arguments["argv"][-1]).entry_path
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

            return DesktopBrowserExecutor(root, self.service.browser_host, owner, publish)
        return BrowserSdkExecutor(root, data_dir, publish=publish, **options)

    def action_details(self, arguments: dict[str, Any]) -> dict[str, JsonValue]:
        scenario = BrowserScenario.model_validate_json(arguments["argv"][-1])
        return {
            "validation_backend": "playwright_sdk",
            "browser_engine": scenario.engine,
            "browser_assertions": sum(call.tool in ASSERTION_TOOLS for call in scenario.calls),
            "browser_scenario": scenario.model_dump(mode="json"),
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
            result["assertion_references"] = browser_assertion_references(
                str(result["process_id"]), scenario.model_dump(mode="json"), report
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
                **({"browser_error": browser_error} if not passed and browser_error else {}),
            }
        ),
    }
    return message
