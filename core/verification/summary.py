"""Describe only current receipts for delivery, independently of the graph message type."""

from typing import Any

from zeekagent.domain.serialization import canonical_json


def evidence_summary(status: str, reason: str, reports: dict[str, dict[str, Any]]) -> str:
    return (
        "Verification "
        + status
        + ": "
        + reason
        + "\n"
        + "\n".join(
            name + ": " + item["report"]["status"] + " -- " + item["report"]["summary"]
            for name, item in sorted(reports.items())
            if not item.get("stale")
        )
        + "\nService-observed validation evidence (data):\n"
        + canonical_json(
            {
                name: [
                    {
                        key: receipt.get(key)
                        for key in (
                            "process_id",
                            "status",
                            "exit_code",
                            "termination_reason",
                            "execution_origin",
                        )
                    }
                    for receipt in item.get("receipts", [])
                ]
                for name, item in sorted(reports.items())
                if not item.get("stale")
            }
        )
    )
