"""Bound parent strategy adjustments independently of source defect repairs."""

from typing import Any

from zeekagent.domain.serialization import content_digest

MAX_STRATEGY_RECOVERIES = 3

RECOVERY_INSTRUCTIONS = (
    "Recover a failed verification specialist as the MAIN agent. The child exhausted its "
    "local recovery or could not complete its model response; this does not establish a code "
    "defect. Review its sanitized error, invocation and task identities, saved artifacts, "
    "and existing command receipts before choosing a different strategy. Narrow or split the "
    "remaining investigation, inspect the relevant sources yourself, or provide the missing "
    "evidence through your normal controlled tools. Do not restart implementation or repeat "
    "completed effects. Reconcile any unknown result before another execution. Preserve user "
    "permissions, sandbox isolation and original developer file ownership. Do not edit source "
    "solely to fix report formatting. Do not claim that the failed child passed. Finish with "
    "a concise handoff explaining what changed in the approach, evidence to reuse, and the "
    "remaining checks. The service will reassess only failed or invalidated checks. An unchanged "
    "failure will require a user decision instead of another identical automatic cycle. "
    "Tasks marked managed_by=verification belong to the pipeline and retain their captured "
    "input files. Do not accept, resume or take over them through reply_agent_task. Inspect "
    "their reports and return your strategy or repaired evidence so the pipeline schedules "
    "the required checks on a fresh snapshot. Do not create a separate review or testing "
    "consultation for those same verification duties, or wait for fresh independent reviews "
    "inside this recovery step. Once the demonstrated gap is addressed, return the concise "
    "evidence handoff. Start a focused analysis task only for a concrete unresolved "
    "design or dependency question; do not turn a local repair into another general audit. "
)


def failure_keys(state: dict[str, Any]) -> list[str]:
    return [
        content_digest(
            {
                "check": name,
                "check_digest": item.get("check_digest"),
                "snapshot": item["snapshot"].get("digest"),
                "environment": item["snapshot"].get("capture_config_digest"),
                "error": item["failure"].get("error"),
            }
        )
        for name, item in sorted(state["reports"].items())
        if item["report"]["status"] == "blocked" and item.get("failure")
    ]
