"""Small scenario contracts for controlled SDK browser actions."""

from difflib import get_close_matches
from pathlib import PureWindowsPath
from typing import Annotated, Any, Literal, Self
from urllib.parse import quote

from pydantic import Field, ValidationInfo, field_validator, model_validator

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.models import StrictModel
from zeekagent.domain.processes import CommandInput

ORIGIN = "https://preview.zeek.invalid"
ASSERTION_TOOLS = frozenset(
    {
        "browser_verify_element_visible",
        "browser_verify_element_hidden",
        "browser_verify_list_visible",
        "browser_verify_text_visible",
        "browser_verify_value",
        "browser_verify_form_values",
        "browser_verify_saved_json",
        "browser_verify_expression",
    }
)
ALLOWED_TOOLS = ASSERTION_TOOLS | frozenset(
    {
        "browser_snapshot",
        "browser_click",
        "browser_tap",
        "browser_hover",
        "browser_drag",
        "browser_fill_form",
        "browser_begin_form_edit",
        "browser_type",
        "browser_press_key",
        "browser_press_keys",
        "browser_select_option",
        "browser_mouse_click_xy",
        "browser_mouse_drag_xy",
        "browser_mouse_move_xy",
        "browser_mouse_down",
        "browser_mouse_up",
        "browser_mouse_wheel",
        "browser_take_screenshot",
        "browser_evaluate",
        "browser_resize",
        "browser_check_viewport",
        "browser_navigate",
        "browser_reload",
        "browser_expect_dialog",
        "browser_download",
        "browser_upload",
        "browser_corrupt_saved_json",
        "browser_add_init_script",
        "browser_console_messages",
        "browser_network_requests",
        "browser_wait_for",
    }
)


class BrowserCall(StrictModel):
    tool: Annotated[str, Field(pattern=r"^browser_[a-z_]+$")] = Field(
        description="Action name. Use the tool field, with action parameters inside arguments."
    )

    @model_validator(mode="before")
    @classmethod
    def explicit_call_envelope(cls, value: Any) -> Any:
        if (
            isinstance(value, dict)
            and "tool" not in value
            and not set(value) - {"arguments", "requirement"}
        ):
            arguments = value.get("arguments")
            if isinstance(arguments, dict) and "function" in arguments:
                raise ValueError(
                    "Missing required field tool. arguments.function does not select an action. "
                    "Use tool=browser_evaluate to observe a value, or "
                    "tool=browser_verify_expression to assert the intended expected value. "
                    'For example: {"tool":"browser_evaluate","arguments":'
                    '{"function":"() => document.title"}}. No action was executed.'
                )
            raise ValueError(
                "Missing required field tool. Set the admitted action name explicitly, e.g. "
                '{"tool":"browser_click","arguments":{"target":"button#start"}}. '
                "No action was executed."
            )
        if isinstance(value, dict) and (
            "tool" not in value or set(value) - {"tool", "arguments", "requirement"}
        ):
            if "expected" in value and value.get("tool") == "browser_verify_expression":
                raise ValueError(
                    "Move expected inside arguments.expected, beside arguments.function; "
                    "expected is not a calls item field. Use "
                    '{"tool":"browser_verify_expression","arguments":'
                    '{"function":"() => document.title","expected":"Task Board"}}. '
                    "Keep the intended expected value unchanged. No action was executed."
                )
            raise ValueError(
                'Each calls item uses {"tool":"browser_click","arguments":{"target":'
                '"button#start"},"requirement":"Start the game"}. Put parameters inside '
                "arguments; name/action are not tool aliases. No action was executed."
            )
        return value

    @field_validator("tool")
    @classmethod
    def admitted_tool(cls, value: str) -> str:
        if value not in ALLOWED_TOOLS:
            matches = get_close_matches(value, sorted(ALLOWED_TOOLS), n=3, cutoff=0.6)
            hint = (
                "Closest admitted actions: " + ", ".join(matches) + ". "
                if matches
                else "Use the action names documented by run_browser. "
            )
            raise ValueError("Unknown browser action. " + hint + "No action was executed.")
        return value

    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description="Parameters for this action. For browser_verify_expression, put function and "
        "optional expected inside this arguments object, never beside tool. A returned object "
        "needs an explicit expected value; without expected the function must return boolean true.",
        examples=[
            {
                "function": "() => ({title:document.title})",
                "expected": {"title": "Task Board"},
            }
        ],
    )
    requirement: Annotated[str, Field(max_length=256)] = ""

    @model_validator(mode="after")
    def screenshot_defaults(self) -> Self:
        # Screenshots use CSS pixels unless the caller explicitly requests device pixels.
        # Normalize before recording the scenario; explicit resolutions remain unchanged.
        if self.tool == "browser_take_screenshot" and "scale" not in self.arguments:
            self.arguments = {**self.arguments, "scale": "css"}
        return self

    @field_validator("arguments")
    @classmethod
    def private_output_names(cls, arguments: dict[str, Any]) -> dict[str, Any]:
        if "filename" in arguments:
            name = arguments["filename"]
            if (
                not isinstance(name, str)
                or not name
                or len(name) > 180
                or any(ord(char) < 32 or char in '/\\:<>"|?*' for char in name)
                or name.endswith((".", " "))
                or PureWindowsPath(name).is_reserved()
            ):
                raise ValueError(
                    "filename must be a simple output name, such as narrow-360.png. "
                    "The service stores it in private scratch and returns a durable artifact; "
                    "host paths, subdirectories and device names are not supported."
                )
        return arguments


class BrowserServiceMount(StrictModel):
    handoff_id: Annotated[str, Field(min_length=1, max_length=200)]
    entry_path: Annotated[str, Field(min_length=1, max_length=4096)] = Field(
        description="Local snapshot copy of the adopted Python WSGI file exporting application."
    )
    mount: Annotated[str, Field(pattern=r"^(?:/[A-Za-z0-9_-]+)+$", max_length=160)] = "/api"

    @field_validator("entry_path")
    @classmethod
    def service_entry(cls, value: str) -> str:
        if not value.endswith(".py"):
            raise ValueError("The service entry must export a Python WSGI application.")
        return validate_snapshot_path(value)


class _BrowserScenario(StrictModel):
    service: BrowserServiceMount | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="For joint HTTP verification, mount the exact WSGI service file previously "
        "read via the recipient Run's file handoff. Requires Chromium, HTTP, and "
        "run_validation permission. Reopening must read the resource identified by Location, "
        "the returned record_id or id, or the same PUT/PATCH resource.",
    )
    entry_mode: Literal["preview", "file", "http"] = Field(
        default="preview",
        exclude_if=lambda value: value == "preview",
        description="Chromium entry transport: preview is isolated HTTPS; file uses the real "
        "file protocol over owned snapshot bytes; http uses an owned loopback server. A declared "
        "service mounts the exact adopted WSGI application. Other HTTP paths serve snapshot files. "
        "Arbitrary host paths and servers remain inaccessible. Navigation records the actual URL.",
    )
    entry_path: Annotated[str, Field(min_length=1, max_length=4096)] = Field(
        description="Workspace-root-relative entry file, in the same namespace as input_paths.",
        examples=["game/index.html"],
    )
    input_paths: Annotated[list[str], Field(min_length=1, max_length=256)] = Field(
        description="Workspace-root-relative snapshot files/subtrees including entry_path and "
        "all page dependencies. Prefer exact files when their complete resource set is known; "
        "a directory also captures unrelated documentation and invalidates its receipt when "
        "those files change. Include every actual script, style, asset and fetched resource; "
        "use a subtree when needed for the resource set. The browser cannot borrow missing "
        "files from the live workspace.",
        examples=[["game/index.html", "game/app.js", "game/styles.css"]],
    )
    calls: Annotated[list[BrowserCall], Field(max_length=128)] = Field(
        default_factory=list,
        description="Every step, including assertions, needs its own tool field. Put action "
        "parameters inside arguments; form fields belong in browser_fill_form arguments.fields.",
        examples=[[{"tool": "browser_click", "arguments": {"target": "button#start"}}]],
    )
    timeout_seconds: Annotated[int, Field(strict=True, ge=1, le=600)] = 120

    @field_validator("entry_path")
    @classmethod
    def entry_is_relative(cls, value: str) -> str:
        validate_snapshot_path(value)
        return value

    @field_validator("input_paths")
    @classmethod
    def exact_input_paths(cls, paths: list[str], info: ValidationInfo) -> list[str]:
        paths = CommandInput.exact_input_paths(paths)
        entry = info.data.get("entry_path")
        if isinstance(entry, str) and not any(
            path == "." or entry == path or entry.startswith(path + "/") for path in paths
        ):
            raise ValueError(
                "Use the same workspace-root-relative paths for entry_path and input_paths. "
                'For example, entry_path="game/index.html" with input_paths=["game"] or its '
                "exact page and resource files. Keep the declared input scope minimal."
            )
        return paths

    @model_validator(mode="after")
    def fixed_entry_actions(self) -> Self:
        entry_url = ORIGIN + "/" + quote(self.entry_path, safe="/")
        expanded_actions = 0
        for index, call in enumerate(self.calls):
            keys = call.arguments.get("keys")
            expanded_actions += (
                len(keys) if call.tool == "browser_press_keys" and isinstance(keys, list) else 1
            )
            if call.tool == "browser_navigate" and call.arguments.get("url") != entry_url:
                raise ValueError(
                    f"calls[{index}].arguments.url must reopen this scenario's fixed entry: "
                    + entry_url
                )
        if expanded_actions > 128:
            raise ValueError(
                "A scenario supports at most 128 expanded actions; every key in "
                "browser_press_keys counts as one action. Split independent checks."
            )
        if len(self.model_dump_json().encode()) > 24000:
            raise ValueError(
                "Split this browser scenario into smaller independently meaningful checks."
            )
        return self


class BrowserScenario(_BrowserScenario):
    engine: Literal["chromium", "webkit"] = "chromium"

    @model_validator(mode="after")
    def admitted_entry_transport(self) -> Self:
        if self.service:
            if self.engine != "chromium" or self.entry_mode != "http":
                raise ValueError("A mounted service requires the paired Chromium HTTP entry.")
            if not any(
                path == "."
                or self.service.entry_path == path
                or self.service.entry_path.startswith(path + "/")
                for path in self.input_paths
            ):
                raise ValueError("Include the exact adopted service file in input_paths.")
            entry_url = "/" + self.entry_path
            if entry_url == self.service.mount or entry_url.startswith(self.service.mount + "/"):
                raise ValueError("The page entry must be outside the service URL mount.")
        if self.engine != "chromium" and self.entry_mode != "preview":
            raise ValueError("File and HTTP snapshot entries require paired Chromium.")
        if self.engine != "chromium" and any(c.tool == "browser_tap" for c in self.calls):
            raise ValueError(
                "Native touch requires paired Chromium. No mouse fallback is available."
            )
        if self.engine != "chromium" and any(
            call.tool
            in {
                "browser_download",
                "browser_upload",
                "browser_corrupt_saved_json",
                "browser_verify_saved_json",
            }
            for call in self.calls
        ):
            raise ValueError("Download capture requires paired Chromium.")
        for index, call in enumerate(self.calls):
            if call.tool not in {"browser_upload", "browser_corrupt_saved_json"}:
                continue
            source = call.arguments.get("download_step")
            if (
                type(source) is not int
                or not 0 <= source < index
                or self.calls[source].tool != "browser_download"
            ):
                earlier = [
                    n
                    for n, step in enumerate(self.calls[:index])
                    if step.tool == "browser_download"
                ]
                raise ValueError(
                    f"calls[{index}].arguments.download_step must name an earlier browser_download "
                    f"calls index. Prior download indices (zero-based): {earlier}. "
                    "No action was executed."
                )
        keys: set[str] = set()
        for call in self.calls:
            if call.tool not in {"browser_corrupt_saved_json", "browser_verify_saved_json"}:
                continue
            key = call.arguments.get("key")
            if not isinstance(key, str) or not 0 < len(key) <= 160:
                raise ValueError("Select one observed saved JSON key in the isolated page.")
            if call.tool == "browser_corrupt_saved_json":
                if key in keys or len(keys) >= 8:
                    raise ValueError(
                        "A scenario may capture up to eight distinct saved JSON originals once."
                    )
                keys.add(key)
            elif key not in keys:
                raise ValueError(
                    "A saved JSON assertion needs an earlier fault for that exact key."
                )
        return self


class RecordedBrowserScenario(_BrowserScenario):
    """Decode settled historical receipts without admitting a retired backend to new requests."""

    engine: Literal["chromium", "webkit", "webview2"] = "webview2"
