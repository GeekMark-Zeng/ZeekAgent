"""Publish a durable human-facing stop result with the existing question transaction."""

from pydantic import JsonValue

from zeekagent.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run
from zeekagent.persistence.run_repository import run_event
from zeekagent.persistence.transactions import Transaction


async def record_verification_round_result(
    history: HistoryService, transaction: Transaction, run: Run, question_id: str, reason: str
) -> None:
    phase = next(
        (
            item
            for item in reversed(run.phases)
            if item.phase == "verify" and item.generation == run.generation
        ),
        None,
    )
    reports = phase.details.get("reports", {}) if phase else {}
    checks: list[JsonValue] = []
    if isinstance(reports, dict):
        for name, item in reports.items():
            report = item.get("report", {}) if isinstance(item, dict) else {}
            if isinstance(report, dict):
                checks.append(
                    {
                        "name": name,
                        "status": "stale"
                        if isinstance(item, dict) and item.get("stale")
                        else report.get("status", "blocked"),
                        "answer": report.get("user_answer") or "",
                    }
                )
    message = await history.record_message(
        transaction,
        run.session_id,
        "assistant",
        [
            ContentBlock(
                type="text",
                text=(
                    "Changes are saved, but required verification is incomplete. "
                    "The remaining checks need attention before a verified delivery can be claimed."
                ),
                data={
                    "kind": "verification_round_result",
                    "run_id": run.id,
                    "question_id": question_id,
                    "reason": reason,
                    "checks": checks,
                },
            )
        ],
        turn_id=run.turn_id,
        source_ids=[question_id],
    )
    await run_event(
        transaction,
        run,
        "message.completed",
        {
            "message_id": message.id,
            "content_digest": message.content_digest,
            "message_url": f"/api/v1/messages/{message.id}",
        },
    )
