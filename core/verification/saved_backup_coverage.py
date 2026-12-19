"""Require one current recovery journey; a healthy export or a retried write cannot establish it."""

from typing import Any, Final

from zeekagent.domain.verification import AcceptanceEvidence
from zeekagent.domain.verification_coverage import CoverageRequirement

RECOVERY: Final = "saved_backup_recovery"
ENTRY = {"browser_reload", "browser_navigate"}
SCRIPTED = {"browser_evaluate", "browser_add_init_script"}


def backup_obligation(intent: dict[str, Any], rendered: bool) -> CoverageRequirement | None:
    outcomes = intent.get("acceptance_outcomes") or []
    if not rendered:
        return None
    explicit = any(item.get("kind") == "backup_restore" for item in outcomes)
    if not explicit and not (
        any(item.get("persistent") for item in outcomes)
        and any(item.get("kind") == "data_semantics" for item in outcomes)
    ):
        return None
    return CoverageRequirement(
        id=RECOVERY,
        requirement="For a JSON localStorage ledger with file backup/import, export the populated "
        "ledger, "
        "corrupt its existing stored JSON, reload and prove the original unreadable bytes are "
        "protected. Import the exact original backup through the real control and verify the "
        "original data immediately and after reopening. A retried quota write is a separate case. "
        "If this storage/backup interface does not exist, cite its actual implementation.",
        browser_required=True,
        inspection_allowed=not explicit,
    )


def _calls(action: dict[str, Any]) -> list[dict[str, Any]]:
    if action.get("validation_backend") != "playwright_sdk":
        return []
    return list((action.get("browser_scenario") or {}).get("calls") or [])


def observed_saved_json_backup(actions: dict[str, dict[str, Any]]) -> bool:
    # File import/export alone does not establish that a page uses Web Storage.
    return any(
        {"browser_download", "browser_corrupt_saved_json", "browser_upload"}
        <= {c.get("tool") for c in _calls(action)}
        for action in actions.values()
    )


def _witness(calls: list[dict[str, Any]], cited: set[int]) -> bool:
    for index, fault in enumerate(calls):
        if fault.get("tool") != "browser_corrupt_saved_json":
            continue
        args = fault.get("arguments", {})
        key, source = args.get("key"), args.get("download_step")
        if not key or type(source) is not int or not 0 <= source < index:
            continue
        if calls[source].get("tool") != "browser_download":
            continue
        stage = "enter"
        for pos in range(index + 1, len(calls)):
            tool = calls[pos].get("tool")
            params = calls[pos].get("arguments", {})
            if tool in SCRIPTED or tool == "browser_corrupt_saved_json":
                break
            if tool == "browser_upload":
                if (
                    stage != "upload"
                    or type(params.get("download_step")) is not int
                    or params.get("download_step") != source
                ):
                    break
                if "fixture" in params:
                    # A rejected variant is never a restore. Require another cited
                    # byte-for-byte protection check before allowing the original.
                    fixture = params["fixture"]
                    if not isinstance(fixture, dict) or fixture.get("kind") not in (
                        "invalid_json",
                        "replace",
                    ):
                        break
                    stage = "recheck_protection"
                else:
                    stage = "restored"
            elif tool in ENTRY:
                if stage == "enter":
                    stage = "protected"
                elif stage == "reopen":
                    stage = "durable"
                elif stage in {"restored", "recheck_protection"}:
                    break
            elif pos in cited and tool == "browser_verify_saved_json" and params.get("key") == key:
                if (
                    stage in {"protected", "recheck_protection"}
                    and params.get("state") == "protected"
                ):
                    stage = "upload"
                elif stage == "restored" and params.get("state") == "restored":
                    stage = "reopen"
                elif stage == "durable" and params.get("state") == "restored":
                    return True
    return False


def backup_steps(action: dict[str, Any], steps: set[int]) -> bool:
    """Check a single native journey for both preflight and the cited coverage gate."""
    return _witness(_calls(action), steps)


def backup_witness(item: AcceptanceEvidence, actions: dict[str, dict[str, Any]]) -> bool:
    refs: dict[str, set[int]] = {}
    for ref in item.scenario.assertions if item.scenario else []:
        if ref.browser_step is not None:
            refs.setdefault(ref.process_id, set()).add(ref.browser_step)
    return any(backup_steps(actions.get(pid, {}), steps) for pid, steps in refs.items())
