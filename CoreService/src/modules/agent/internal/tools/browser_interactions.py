"""Mechanical witnesses for input modality and a saved state in one browser journey."""

import re
from typing import Any

from zeekagent.domain.acceptance_outcomes import OutcomeRequirement
from zeekagent.domain.browser_tools import ASSERTION_TOOLS
from zeekagent.domain.serialization import canonical_json

NATIVE_INPUT = {"browser_type", "browser_fill_form", "browser_select_option"}
NATIVE_COMMIT = {
    "browser_click",
    "browser_tap",
    "browser_press_key",
    "browser_press_keys",
    "browser_mouse_click_xy",
}
ENTRY = {"browser_reload", "browser_navigate"}
_VISIBLE = ASSERTION_TOOLS - {"browser_verify_expression", "browser_verify_saved_json"}
_PASSIVE = ASSERTION_TOOLS | {
    "browser_wait_for",
    "browser_check_viewport",
    "browser_snapshot",
    "browser_take_screenshot",
    "browser_console_messages",
    "browser_network_requests",
}
# Older checkpoints used behavior for explicit touch requests. A narrow layout
# alone says nothing about input modality. Keep the original criterion identity.
_LEGACY_TOUCH = re.compile(
    r"\btouch[- ]?screen\b|\btouch (?:input|interaction|controls?|gestures?|taps?|support)\b"
    r"|\b(?:by|via|using|with) touch\b|\bsupports? touch(?=\s*(?:$|[.,;:!?]|\[))"
    r"|\u89e6(?:\u5c4f|\u63a7|\u6478)",
    re.IGNORECASE,
)
_EXCLUDED = re.compile(
    r"\b(?:no|without|not(?: require| support)?)\s+$"
    r"|(?:\u65e0\u9700|\u4e0d(?:\u9700\u8981|\u8981\u6c42|\u652f\u6301))\s*$",
    re.IGNORECASE,
)


def touch_request(kind: str, text: str) -> bool:
    return (
        kind == "touch"
        or kind == "behavior"
        and any(
            not _EXCLUDED.search(text[: match.start()]) for match in _LEGACY_TOUCH.finditer(text)
        )
    )


def needs_touch(item: OutcomeRequirement) -> bool:
    return touch_request(item.kind, item.requirement)


def needs_reload_pair(item: OutcomeRequirement) -> bool:
    return (
        item.persistent
        and item.kind in {"behavior", "touch"}
        and (item.viewport != "any" or needs_touch(item))
    )


def viewport_hint(viewport: str) -> str:
    if viewport == "desktop":
        return "Use browser_resize to at least 768 CSS px before interacting. "
    if viewport == "narrow":
        return "Use browser_resize to at most 480 CSS px before interacting. "
    return ""


TOUCH_HINT = (
    "Use browser_tap on the visible control, then cite a native assertion on the resulting "
    "visible state in the same viewport. Clicks, scripts and the tap itself are not assertions."
)
RELOAD_HINT = (
    "Operate through a native control. Cite both matching state assertions, before and after "
    "browser_reload in one process and viewport. Repeat the same assertion tool and arguments."
)


def _activation(calls: list[dict[str, Any]], step: int) -> int:
    index = step - 1
    while index >= 0:
        tool = calls[index].get("tool")
        if tool not in _PASSIVE or tool == "browser_verify_expression":
            break
        index -= 1
    return index


def touch_outcomes(calls: list[dict[str, Any]], steps: set[int], taps: frozenset[int]) -> set[int]:
    """Only a subsequent observable result of an actual tap can witness touch."""
    if not taps:
        return set()
    return {
        step
        for step in steps
        if calls[step]["tool"] in _VISIBLE
        and (index := _activation(calls, step)) in taps
        and calls[index].get("tool") == "browser_tap"
    }


def reload_pairs(calls: list[dict[str, Any]], steps: set[int]) -> list[tuple[int, int]]:
    """Match cited observations around a single reload without spanning another input or resize."""
    pairs = []
    saved: dict[str, int] = {}
    restored: dict[str, int] = {}
    active = False
    for index, call in enumerate(calls):
        tool = call.get("tool")
        if tool == "browser_reload":
            restored, saved, active = saved, {}, False
        elif tool not in _PASSIVE:
            active = tool in NATIVE_COMMIT | NATIVE_INPUT | {"browser_upload"}
            saved.clear()
            restored.clear()
        elif index in steps and tool in ASSERTION_TOOLS:
            args = call.get("arguments", {})
            if tool == "browser_verify_expression" and "expected" not in args:
                continue
            key = canonical_json([tool, args])
            if active:
                saved[key] = index
            elif key in restored:
                pairs.append((restored.pop(key), index))
    return pairs
