"""Apply a user's configuration passages to their verified existing work items."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.directed_inputs import (
    Recipient,
    addressed_recipients,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_references import (
    ExecutionOwner,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_settings import (
    CancelRun,
    PreparedEdit,
    ResolveModel,
    WorkItemSettings,
    apply_edit,
    conflict,
    prepare_edit,
    read_settings,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    objectives,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.hyper_execution_settings import (
    HyperTaskSettingsPatch,
    HyperTaskSettingsReceipt,
)
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.hyper_native_reference import NativeReference
from zeekagent.domain.hyper_objectives import HyperInputSubmit
from zeekagent.domain.hyper_receiver_preferences import (
    ReceiverDirective,
    merged_settings,
    receiver_directives,
    unclear,
)
from zeekagent.domain.hyper_source_text import addressed_instructions
from zeekagent.ports.api.coordinator_models import ModelLookup

CONFIGURED = "work_item_settings"
Range = tuple[int, int]
Recipients = dict[Recipient, list[Range]]
Locate = Callable[
    [AsyncConnection],
    Awaitable[tuple[str | None, dict[str, ExecutionOwner], dict[str, NativeReference], list[str]]],
]


@dataclass(frozen=True)
class SettingsControl:
    resolve: ResolveModel
    cancel: CancelRun


@dataclass
class MessageEdits:
    directives: dict[Range, ReceiverDirective] = field(default_factory=dict)
    prepared: dict[str, tuple[tuple[Range, ...], PreparedEdit]] = field(default_factory=dict)

    def work(self, recipients: Recipients) -> Recipients:
        """A settings-only passage is not new work and cannot become a delivery requirement."""
        if not self.directives:
            return recipients
        work: Recipients = {}
        matched = set()
        for receiver, ranges in recipients.items():
            controls = tuple(span for span in ranges if span in self.directives)
            if controls:
                edit = self.prepared.get(receiver.item)
                if not edit or edit[0] != controls:
                    raise conflict("work_item_control_changed", "The addressed work item changed.")
                matched.add(receiver.item)
                if level := edit[1].patch.permission_level:
                    receiver = replace(receiver, permission=level)
            pending = [
                span
                for span in ranges
                if span not in self.directives or not self.directives[span].settings_only
            ]
            if pending:
                work[receiver] = pending
        if matched != self.prepared.keys():
            raise conflict("work_item_control_changed", "The addressed work item changed.")
        return work

    async def apply(
        self,
        tx: Transaction,
        control: SettingsControl,
        source: str,
        revision: int,
        now: str,
        selected: HyperReportReference | None,
    ) -> frozenset[str]:
        receipts = []
        restarting = set()
        for item, (ranges, edit) in self.prepared.items():
            current = await read_settings(tx.connection, item, routes=edit.model is not None)
            result = await apply_edit(
                tx, current, edit, control.cancel, source_input=source, source_ranges=ranges
            )
            receipt = HyperTaskSettingsReceipt.model_validate(result.body)
            receipts.append(receipt)
            if (
                receipt.model_effect == "pending_restart"
                and receipt.settings_revision > current.revision
            ):
                restarting.add(item)
        first = receipts[0]
        await tx.connection.execute(
            insert(transitions).values(
                id="settings-result:" + source,
                objective_id=first.objective_id,
                scope_kind="input",
                scope_id=source,
                cause_ref=source,
                expected_version=revision,
                input_revision=revision,
                database_epoch=self.prepared[first.task_id][1].patch.database_epoch,
                action=CONFIGURED,
                status="recorded",
                created_at=now,
                updated_at=now,
                coordinator_binding_snapshot={
                    "changes": [r.model_dump(mode="json") for r in receipts],
                    **({"selected": selected.model_dump(mode="json")} if selected else {}),
                },
            )
        )
        return frozenset(restarting)


async def prepare_message(
    db: Database,
    body: HyperInputSubmit,
    lookup: ModelLookup,
    control: SettingsControl,
    locate: Locate,
) -> MessageEdits:
    result = MessageEdits()
    if not body.continue_from and next(addressed_instructions(body.text), None) is None:
        return result
    for directive in receiver_directives(body.text):
        left, right = directive.start, directive.end
        while left < right and body.text[left].isspace():
            left += 1
        while right > left and body.text[right - 1].isspace():
            right -= 1
        result.directives[left, right] = directive
    if not result.directives:
        return result
    snapshots: list[tuple[tuple[Range, ...], WorkItemSettings, HyperTaskSettingsPatch]] = []
    async with db.engine.connect() as conn:
        await conn.exec_driver_sql("BEGIN")
        goal, owners, native, _ = await locate(conn)
        if not goal:
            return result
        row = (
            (await conn.execute(select(objectives).where(objectives.c.id == goal)))
            .mappings()
            .one_or_none()
        )
        if row is None:
            return result
        recipients = await addressed_recipients(
            conn, row, body.text, owners, body.continue_from, native_references=frozenset(native)
        )
        for receiver, ranges in recipients.items():
            spans = tuple(span for span in ranges if span in result.directives)
            if not spans:
                continue
            choices = [result.directives[span] for span in spans]
            values = merged_settings(choices)
            if values is None:
                raise unclear()
            model_edit = bool(values.keys() & {"model_ref", "reasoning_effort"})
            target = await read_settings(conn, receiver.item, routes=model_edit)
            name = values.get("model_ref")
            if name and "/" not in name:
                values["model_ref"] = lookup.receiver_reference(name, target.routes)
            immediate = target.run and model_edit and any(choice.immediate for choice in choices)
            patch = HyperTaskSettingsPatch.model_validate(
                {
                    "database_epoch": body.database_epoch,
                    "control_epoch": target.control_epoch,
                    "objective_control_epoch": target.parent_epoch,
                    "expected_run_id": target.run,
                    "apply_mode": "stop_then_restart" if immediate else "next_turn",
                    **values,
                }
            )
            snapshots.append((spans, target, patch))
    for spans, target, patch in snapshots:
        edit = await prepare_edit(target, patch, target.revision, control.resolve)
        result.prepared[target.item] = spans, edit
    return result


async def settings_history(
    conn: AsyncConnection, goal: str, sources: list[str]
) -> dict[str, list[HyperTaskSettingsReceipt]]:
    if not sources:
        return {}
    t = transitions.c
    rows = await conn.execute(
        select(t.scope_id, t.coordinator_binding_snapshot).where(
            t.id.in_(["settings-result:" + source for source in sources]),
            t.objective_id == goal,
            t.action == CONFIGURED,
            t.scope_kind == "input",
            t.status == "recorded",
        )
    )
    return {
        source: [HyperTaskSettingsReceipt.model_validate(data) for data in snapshot["changes"]]
        for source, snapshot in rows
    }


async def selected_source(
    conn: AsyncConnection, goal: str, source: str
) -> HyperReportReference | None:
    t = transitions.c
    snapshot = await conn.scalar(
        select(t.coordinator_binding_snapshot).where(
            t.id == "settings-result:" + source,
            t.action == CONFIGURED,
            t.objective_id == goal,
            t.scope_kind == "input",
            t.scope_id == source,
            t.cause_ref == source,
        )
    )
    return (
        HyperReportReference.model_validate(snapshot["selected"])
        if snapshot and snapshot.get("selected")
        else None
    )
