"""Admit user outcomes against exact receipts and the actual native interaction sequence."""

import re
from collections.abc import Iterable
from typing import Any

from pydantic import JsonValue

from zeekagent.domain.acceptance_outcomes import VIEWPORT_SUFFIX, OutcomeRequirement, UserOutcome
from zeekagent.domain.browser_tools import ASSERTION_TOOLS
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import AcceptanceEvidence, VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.runtime.browser_interactions import (
    ENTRY,
    NATIVE_COMMIT,
    NATIVE_INPUT,
    RELOAD_HINT,
    TOUCH_HINT,
    needs_reload_pair,
    needs_touch,
    reload_pairs,
    touch_outcomes,
    viewport_hint,
)
from zeekagent.modules.agent.internal.verification.cli_transaction_evidence import Witnesses

_RESTART = re.compile(
    r"\u91cd\u542f\u540e|\u8de8\u8fdb\u7a0b\u91cd\u542f"
    r"|\b(?:after|across|survives?)\s+(?:an? |the )?(?:(?:process|CLI|application) )?restarts?\b",
    re.I,
)


def _restart_required(item: OutcomeRequirement) -> bool:
    return (
        item.kind == "behavior"
        and not needs_touch(item)
        and item.viewport == "any"
        and item.persistent
        and _RESTART.search(item.requirement) is not None
    )


def outcome_requirements(intent: dict[str, Any]) -> list[OutcomeRequirement]:
    requirements: dict[str, OutcomeRequirement] = {}
    outcomes = [
        UserOutcome.model_validate(value) for value in intent.get("acceptance_outcomes", [])
    ]
    if (
        outcomes
        and "data_integrity" in intent.get("verification_risks", [])
        and not any(item.kind == "data_semantics" for item in outcomes)
    ):
        outcomes.append(
            UserOutcome(
                requirement="Reject semantically invalid values of correct primitive types and "
                "accept "
                "valid boundaries through the real input path. Cover applicable calendar validity, "
                "numeric ranges and exact aggregates; parsing alone is not semantic validity.",
                kind="data_semantics",
                viewports=[],
                persistent=False,
            )
        )
    for outcome in outcomes:
        viewports: list[str] = sorted(set(outcome.viewports))
        for viewport in viewports or ["any"]:
            identity = {**outcome.model_dump(mode="json"), "viewports": [], "viewport": viewport}
            identifier = "criterion:" + content_digest(identity)[7:]
            suffix = VIEWPORT_SUFFIX.get(viewport, "")
            requirements[identifier] = OutcomeRequirement.model_validate(
                {
                    "id": identifier,
                    "requirement": outcome.requirement + suffix,
                    "kind": outcome.kind,
                    "viewport": viewport,
                    "persistent": outcome.persistent,
                }
            )
    return list(requirements.values())


_KEYED_REPLAY = re.compile(r"\bidempoten(?:t|cy)\b|\u5e42\u7b49", re.I)
_SAME_KEY = re.compile(
    r"\b(?:same|reused|idempotency)[ -]key\b|\u540c(?:\u4e00|\u6837\u7684?)?\u952e"
    r"|\u5e42\u7b49\u952e",
    re.I,
)
_SUCCESS_ONLY = re.compile(
    r"\bonly (?:on |for )?success(?:ful)?\b|\bsuccessful (?:requests?|operations?) only\b"
    r"|(?:\u4ec5|\u53ea).{0,8}\u6210\u529f|\u5931\u8d25.{0,6}\u4e0d\u5360\u7528",
    re.I,
)
_REPLAY_HINT = (
    "Cite separate executed assertions for retries after success and after a business refusal. "
    "Change the underlying state, retry with identical and conflicting content, and check both "
    "the decision and absence of new effects. A rolled-back storage fault is not a refusal."
)


def _keyed_replay(item: OutcomeRequirement) -> bool:
    text = item.requirement
    return (
        item.kind in {"transaction", "behavior", "editing"}
        and item.viewport == "any"
        and _KEYED_REPLAY.search(text) is not None
        and _SAME_KEY.search(text) is not None
        and not _SUCCESS_ONLY.search(text)
    )


def _minimum_assertions(item: OutcomeRequirement) -> int:
    if item.kind == "documentation":
        return 0
    paired = item.kind == "data_semantics" or needs_reload_pair(item) or _keyed_replay(item)
    return 2 if paired else 1


def execution_minimums(outcomes: Iterable[OutcomeRequirement]) -> dict[str, int]:
    return {item.id: minimum for item in outcomes if (minimum := _minimum_assertions(item))}


def evidence_plan(
    outcomes: list[OutcomeRequirement],
    *,
    command_entry: str | None = None,
    planning_cli: bool = False,
) -> list[JsonValue]:
    """Project the gate's minimum evidence shape without disclosing internal identities."""
    plan: list[JsonValue] = []
    for item in outcomes:
        row = item.model_dump(mode="json", exclude={"id"})
        minimum = _minimum_assertions(item)
        row["minimum_distinct_assertions"] = minimum
        if _keyed_replay(item):
            row["keyed_retries"] = _REPLAY_HINT
        if needs_touch(item):
            row["input_action"] = "browser_tap"
            row["touch_witness"] = TOUCH_HINT
        if needs_reload_pair(item):
            row["reload_witness"] = RELOAD_HINT
        if (
            minimum
            and item.viewport == "any"
            and item.kind not in {"appearance", "navigation"}
            and not needs_touch(item)
        ):
            row["command_reference"] = ["process_id", "test_path", "test_name"]
            if (command_entry or planning_cli) and (
                item.kind in {"editing", "transaction"}
                or _restart_required(item)
                or _keyed_replay(item)
            ):
                row["native_cli"] = {
                    "entry": command_entry,
                    "minimum_launches_in_same_test": _launches(item),
                }
        plan.append(row)
    return plan


def required_outcomes(checks: list[dict[str, Any]]) -> dict[str, str]:
    return {
        item.id: item.requirement
        for value in checks
        if value.get("required", True)
        for item in VerificationCheck.model_validate(value).outcome_requirements
    }


def paired_viewport_outcomes(check: VerificationCheck, items: list[AcceptanceEvidence]) -> bool:
    """Recognize only the two service-issued expansions of one exact frozen requirement."""
    if len(items) != 2:
        return False
    frozen = {item.id: item for item in check.outcome_requirements}
    viewports: set[str] = set()
    originals: set[tuple[str, str, bool]] = set()
    for item in items:
        requirement = frozen.get(item.criterion_id or "")
        if requirement is None or item.requirement != requirement.requirement:
            return False
        suffix = VIEWPORT_SUFFIX.get(requirement.viewport)
        if (
            not suffix
            or not requirement.requirement.endswith(suffix)
            or item.evidence_kind != "execution"
        ):
            return False
        viewports.add(requirement.viewport)
        originals.add(
            (requirement.requirement.removesuffix(suffix), requirement.kind, requirement.persistent)
        )
    return viewports == {"desktop", "narrow"} and len(originals) == 1


def _browser_witness(
    requirement: OutcomeRequirement,
    calls: list[dict[str, Any]],
    steps: set[int],
    taps: frozenset[int],
) -> bool:
    if needs_touch(requirement):
        touched = touch_outcomes(calls, steps, taps)
        if needs_reload_pair(requirement):
            steps = {after for before, after in reload_pairs(calls, steps) if before in touched}
        else:
            steps = touched
    elif needs_reload_pair(requirement):
        steps = {after for _, after in reload_pairs(calls, steps)}
    for step in sorted(steps):
        prefix = calls[:step]
        resized = [i for i, call in enumerate(prefix) if call.get("tool") == "browser_resize"]
        boundary = resized[-1] if resized else -1
        width = prefix[boundary].get("arguments", {}).get("width") if resized else None
        if requirement.viewport != "any" and (
            not isinstance(width, (int, float))
            or isinstance(width, bool)
            or requirement.viewport == "narrow"
            and not 0 < width <= 480
            or requirement.viewport == "desktop"
            and width < 768
        ):
            continue
        segment = prefix[boundary + 1 :]
        if requirement.kind == "navigation":
            entries = [i for i, call in enumerate(segment) if call.get("tool") in ENTRY]
            if entries:
                segment = segment[entries[-1] + 1 :]
            elif resized and any(
                call.get("tool") in NATIVE_COMMIT | NATIVE_INPUT for call in prefix[:boundary]
            ):
                continue
            if any(call.get("tool") == "browser_evaluate" for call in segment):
                continue
            if any(call.get("tool") in NATIVE_COMMIT for call in segment):
                return True
        elif requirement.kind == "editing":
            if calls[step].get("tool") != "browser_verify_form_values":
                continue
            starts = [
                i
                for i, call in enumerate(prefix)
                if i > boundary and call.get("tool") == "browser_begin_form_edit"
            ]
            if not starts:
                continue
            baseline = starts[-1]
            inputs = [
                i
                for i, call in enumerate(prefix)
                if i > boundary and i > baseline and call.get("tool") in NATIVE_INPUT
            ]
            for edited in inputs:
                commits = [
                    i for i in range(edited + 1, step) if prefix[i].get("tool") in NATIVE_COMMIT
                ]
                for committed in commits:
                    if any(call.get("tool") == "browser_evaluate" for call in prefix[edited + 1 :]):
                        continue
                    if not requirement.persistent:
                        return True
                    reloads = [
                        i for i in range(committed + 1, step) if prefix[i].get("tool") in ENTRY
                    ]
                    if any(
                        any(committed < observed < reloaded for observed in steps)
                        for reloaded in reloads
                    ):
                        return True
        elif requirement.kind == "transaction":
            if any(call.get("tool") == "browser_evaluate" for call in segment):
                continue
            for observed in sorted(i for i in steps if boundary < i <= step):
                if not any(
                    call.get("tool") in NATIVE_COMMIT for call in prefix[boundary + 1 : observed]
                ):
                    continue
                if not requirement.persistent:
                    return True
                # Reopening a refund form need not retain the last quantity. Check the
                # very same asserted business result on both sides of a real reload.
                if (
                    calls[observed].get("tool") == calls[step].get("tool")
                    and calls[observed].get("arguments") == calls[step].get("arguments")
                    and any(call.get("tool") == "browser_reload" for call in prefix[observed + 1 :])
                ):
                    return True
        elif requirement.kind == "appearance":
            screenshot_width = width
            for call in calls[boundary + 1 :]:
                if call.get("tool") == "browser_resize":
                    screenshot_width = call.get("arguments", {}).get("width")
                elif call.get("tool") == "browser_take_screenshot" and screenshot_width == width:
                    return True
        else:
            return True
    return False


def missing_browser_shapes(
    intent: dict[str, Any],
    actions: dict[str, dict[str, Any]],
    observed: dict[str, set[int]],
    taps: dict[str, frozenset[int]],
) -> dict[str, str]:
    """Only reject impossible shapes early. A match still requires a cited business assertion."""
    from zeekagent.modules.agent.internal.verification.saved_backup_coverage import (
        RECOVERY,
        backup_steps,
    )

    # Different business requirements may have the same mechanical prerequisites.
    # Check the strongest requested form once per viewport, without pooling processes.
    pending: dict[tuple[str, str], OutcomeRequirement] = {}
    backup = False
    for item in outcome_requirements(intent):
        if item.kind == "backup_restore":
            backup = True
        scoped_behavior = item.viewport != "any" and item.kind in {"behavior", "data_semantics"}
        if (
            not scoped_behavior
            and not needs_touch(item)
            and item.kind
            not in {
                "navigation",
                "editing",
                "transaction",
                "appearance",
            }
        ):
            continue
        key = (item.viewport, "touch" if needs_touch(item) else item.kind)
        if key not in pending or item.persistent:
            pending[key] = item
    for pid, steps in observed.items():
        action = actions.get(pid, {})
        calls = (action.get("browser_scenario") or {}).get("calls", [])
        if not steps or not calls:
            continue
        if backup and backup_steps(action, steps):
            backup = False
        for shape, item in list(pending.items()):
            if _browser_witness(item, calls, steps, taps.get(pid, frozenset())):
                del pending[shape]
    gaps = {}
    for (viewport, kind), requirement in pending.items():
        resize = viewport_hint(viewport)
        description = {
            "touch": TOUCH_HINT,
            "navigation": "Use native navigation before the assertion.",
            "appearance": "Locate a screenshot and an assertion in the same viewport.",
            "editing": "Use browser_begin_form_edit, edit, commit and browser_verify_form_values.",
            "transaction": "Commit through a real control and check the resulting state.",
            "behavior": "Locate a passing assertion for the requested behavior in that viewport.",
            "data_semantics": "Check the requested values in that viewport.",
        }[kind]
        if requirement.persistent and kind in {"editing", "transaction"}:
            description += " Verify the committed result before and after reload."
        if needs_reload_pair(requirement):
            description += " " + RELOAD_HINT
        gaps[viewport + "_" + kind] = resize + description
    if backup:
        gaps[RECOVERY] = (
            "In one journey, download the populated backup, corrupt its stored JSON, reload "
            "and verify protection. Upload the original and verify restoration immediately "
            "and again after reload with browser_verify_saved_json."
        )
    return gaps


def _launches(requirement: OutcomeRequirement) -> int:
    return 2 if requirement.persistent or _keyed_replay(requirement) else 1


def _evidence_error(
    requirement: OutcomeRequirement,
    item: AcceptanceEvidence,
    actions: dict[str, dict[str, Any]],
    cli_witnesses: Witnesses | None,
    command_entry: str | None,
) -> str | None:
    from zeekagent.modules.agent.internal.verification.behavior_coverage import (
        _assertion_error,
        assertion_identity,
    )

    if requirement.kind == "documentation":
        return None if item.dependency_paths else "Cite the inspected documentation dependencies."
    if item.evidence_kind != "execution" or item.scenario is None:
        return "This user outcome needs an executed scenario and concrete assertion references."
    browser_required = (
        needs_touch(requirement)
        or requirement.viewport != "any"
        or requirement.kind
        in {
            "navigation",
            "editing",
            "transaction",
            "appearance",
        }
    )
    browser_steps: dict[str, set[int]] = {}
    distinct = set()
    for reference in item.scenario.assertions:
        action = actions.get(reference.process_id)
        if action is None:
            return "This outcome cites unavailable or unsuccessful execution."
        error = _assertion_error(reference, item, action, False)
        if error:
            return error
        distinct.add(assertion_identity(reference))
        if reference.browser_step is not None:
            browser_steps.setdefault(reference.process_id, set()).add(reference.browser_step)
    if len(distinct) < _minimum_assertions(requirement):
        if _keyed_replay(requirement):
            return _REPLAY_HINT
        if needs_reload_pair(requirement):
            return viewport_hint(requirement.viewport) + RELOAD_HINT
        return "Cite separate assertions for invalid semantic values and a valid accepted boundary."
    if command_entry and _keyed_replay(requirement):
        # One successful retry test and an unrelated assertion are insufficient.
        retries = {
            assertion_identity(ref)
            for ref in item.scenario.assertions
            if ref.test_path
            and ref.test_name
            and cli_witnesses
            and (witness := cli_witnesses.get((ref.process_id, ref.test_path, ref.test_name)))
            and witness[0] == command_entry
            and witness[1] >= _launches(requirement)
        }
        if len(retries) < 2 or command_entry not in item.dependency_paths:
            return _REPLAY_HINT + " Each test must invoke the assigned CLI at least twice."
    restart = command_entry is not None and _restart_required(requirement)
    if browser_required or restart:
        if (
            cli_witnesses
            and requirement.viewport == "any"
            and (restart or requirement.kind in {"transaction", "editing"})
        ):
            for ref in item.scenario.assertions:
                if ref.test_path and ref.test_name:
                    witness = cli_witnesses.get((ref.process_id, ref.test_path, ref.test_name))
                    if (
                        witness
                        and (command_entry is None or witness[0] == command_entry)
                        and witness[0] in item.dependency_paths
                        and witness[1] >= _launches(requirement)
                    ):
                        return None
        if restart:
            return (
                "Opening a database again in one process does not establish a restart. "
                "Cite a passing named test that launches the assigned CLI in separate processes "
                "and verifies the recovered state. Include the entry and test in dependency_paths."
            )
        for identifier, steps in browser_steps.items():
            calls = actions[identifier].get("browser_scenario", {}).get("calls", [])
            if all(0 <= i < len(calls) and calls[i].get("tool") in ASSERTION_TOOLS for i in steps):
                taps = actions[identifier].get("verified_taps", frozenset())
                if _browser_witness(requirement, calls, steps, taps):
                    return None
        if needs_touch(requirement) or needs_reload_pair(requirement):
            instructions = [viewport_hint(requirement.viewport)]
            if needs_touch(requirement):
                instructions.append(TOUCH_HINT)
            if needs_reload_pair(requirement):
                instructions.append(RELOAD_HINT)
            return " ".join(x.strip() for x in instructions if x)
        if (
            requirement.viewport == "any"
            and requirement.kind in {"transaction", "editing"}
            and not browser_steps
        ):
            return (
                "Missing native interaction. For an assigned Python CLI cite a passing named "
                "unittest that launches the actual entry via subprocess and asserts this result. "
                + (
                    "Relaunch and assert persisted state in that same test. "
                    if requirement.persistent
                    else ""
                )
                + "Include the entry and test in dependency_paths. In-process calls alone do not "
                "qualify. For a UI cite a native browser scenario."
            )
        return (
            "No complete native interaction witness in the requested viewport. Navigation must "
            "start at the entry in that viewport; persisted editing needs input, commit, a saved "
            "state assertion, reload and another assertion. A persistent transaction needs a "
            "native commit and the same business-result assertion before and after a reload. "
            "Scripted view changes do not qualify."
        )
    return None


def enforce_outcomes(
    report: VerificationReport,
    check: VerificationCheck,
    actions: dict[str, dict[str, Any]],
    *,
    cli_witnesses: Witnesses | None = None,
    command_entry: str | None = None,
) -> VerificationReport:
    if not check.outcome_requirements:
        return report
    items = list(report.acceptance_items)
    errors: list[str] = []
    for required in check.outcome_requirements:
        matches = [
            i
            for i, item in enumerate(items)
            if item.criterion_id == required.id
            or item.criterion_id is None
            and item.requirement == required.requirement
        ]
        if not matches:
            item = AcceptanceEvidence(
                criterion_id=required.id,
                requirement=required.requirement,
                status="blocked",
                evidence="Required user outcome has no submitted evidence.",
                dependency_paths=[],
            )
            if len(items) < 64:
                items.append(item)
            errors.append(required.requirement + ": " + item.evidence)
            continue
        for index in matches:
            item = items[index]
            error = (
                "The frozen user requirement cannot be renamed or split into ambiguous outcomes."
                if len(matches) != 1 or item.requirement != required.requirement
                else _evidence_error(required, item, actions, cli_witnesses, command_entry)
                if item.status == "passed"
                else None
            )
            if error:
                errors.append(required.requirement + ": " + error)
                if item.status != "failed":
                    items[index] = item.model_copy(update={"status": "blocked", "evidence": error})
    if not errors:
        return report
    failed = report.status == "failed" or any(item.status == "failed" for item in items)
    return report.model_copy(
        update={
            "status": "failed" if failed else "blocked",
            "acceptance_items": items,
            "user_answer": None,
            "summary": (report.summary + "\nUnverified user outcomes: " + " ".join(errors))[:32768],
        }
    )
