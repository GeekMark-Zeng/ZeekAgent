"""Check portable history ownership and parent graphs before allocating local resources."""

from typing import Any

from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.workspace_transfer import WorkspaceBundle


def unique_records(values: list[Any]) -> dict[str, Any]:
    records: dict[str, Any] = {}
    for value in values:
        if value.id in records and records[value.id] != value:
            raise ValueError("A portable identity has conflicting records.")
        records[value.id] = value
    return records


def parents(records: dict[str, Any], field: str) -> None:
    done = set()
    for identifier in records:
        pending = set()
        current: str | None = identifier
        while current is not None and current not in done:
            if current in pending or current not in records:
                raise ValueError("A portable parent graph is cyclic or incomplete.")
            pending.add(current)
            current = getattr(records[current], field)
        done.update(pending)


def validate_history(bundle: WorkspaceBundle) -> None:
    sessions = unique_records([item.session for item in bundle.sessions])
    turns = unique_records([value for item in bundle.sessions for value in item.turns])
    runs = unique_records([value for item in bundle.sessions for value in item.runs])
    invocations = unique_records([value for item in bundle.sessions for value in item.invocations])
    attempts = unique_records([value for item in bundle.sessions for value in item.attempts])
    artifacts = {value.id for value in bundle.artifacts}
    parents(invocations, "parent_id")
    parents(attempts, "parent_attempt_id")
    message_versions: dict[tuple[str, int], Message] = {}
    for item in bundle.sessions:
        message_ids = {message.id for message in item.messages}
        if (
            len(item.links) != len(message_ids)
            or {link.message_id for link in item.links} != message_ids
        ):
            raise ValueError("Portable history requires one context link per message.")
        if any(
            link.context_epoch < 0 or link.context_epoch > item.session.context_epoch
            for link in item.links
        ):
            raise ValueError("A message link has an invalid context epoch.")
        if any(turn.session_id != item.session.id for turn in item.turns):
            raise ValueError("A turn belongs to a different session.")
        if any(run.session_id != item.session.id for run in item.runs):
            raise ValueError("A run belongs to a different session.")
        for message in item.messages:
            key = (message.id, message.version)
            if key in message_versions and message_versions[key] != message:
                raise ValueError("A message version has conflicting snapshots.")
            message_versions[key] = message
            if (
                message.session_id not in sessions
                or message.turn_id is not None
                and message.turn_id not in turns
            ):
                raise ValueError("A message has an unavailable conversation owner.")
            if message.invocation_id is not None and message.invocation_id not in invocations:
                raise ValueError("A message invocation is missing.")
            if message.attempt_id is not None and message.attempt_id not in attempts:
                raise ValueError("A message attempt is missing.")
            if message.content_digest != content_digest(
                [block.model_dump(mode="json") for block in message.content_blocks]
            ):
                raise ValueError("A message content digest is invalid.")
    for turn in turns.values():
        if turn.session_id not in sessions:
            raise ValueError("A portable turn has no session.")
        if turn.effective_run_id is not None and (
            turn.effective_run_id not in runs or runs[turn.effective_run_id].turn_id != turn.id
        ):
            raise ValueError("A turn has an invalid effective run.")
        references = {
            *turn.input.attachments,
            *(block.artifact_id for block in turn.input.content_blocks if block.type == "image"),
        }
        if references - artifacts:
            raise ValueError("A turn references unavailable attachments.")
    for run in runs.values():
        if run.turn_id not in turns or turns[run.turn_id].session_id != run.session_id:
            raise ValueError("A run has an invalid turn owner.")
    for invocation in invocations.values():
        if invocation.run_id not in runs or set(invocation.artifact_ids) - artifacts:
            raise ValueError("An invocation has an invalid run or artifact reference.")
        if (
            invocation.parent_id is not None
            and invocations[invocation.parent_id].run_id != invocation.run_id
        ):
            raise ValueError("An invocation parent crosses runs.")
    for attempt in attempts.values():
        if attempt.run_id not in runs or attempt.invocation_id not in invocations:
            raise ValueError("An attempt has an invalid owner.")
        if invocations[attempt.invocation_id].run_id != attempt.run_id:
            raise ValueError("An attempt and invocation have different run owners.")
        if (
            attempt.parent_attempt_id is not None
            and attempts[attempt.parent_attempt_id].run_id != attempt.run_id
        ):
            raise ValueError("An attempt parent crosses runs.")
