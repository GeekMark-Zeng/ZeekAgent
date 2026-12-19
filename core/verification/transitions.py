"""Verification owns the transition to delivery, regardless of the development strategy."""

from collections.abc import Mapping
from typing import Literal


def after_review(
    state: Mapping[str, object],
) -> Literal["agent", "task_boundary", "verify", "prepare_response"]:
    status = state.get("verification_status")
    if status == "entry_incomplete":
        return "agent"
    if status == "continuing":
        return "task_boundary" if state.get("task_boundary_passed") is False else "verify"
    return "prepare_response"


def after_authorization(
    state: Mapping[str, object],
) -> Literal["response", "release_reply", "verify"]:
    if state.get("verification_status") == "continuing":
        return "verify"
    if state.get("zeek_replay_delivery") or (
        state.get("verification_performed") and not state.get("verification_reply_reusable")
    ):
        return "response"
    return "release_reply"
