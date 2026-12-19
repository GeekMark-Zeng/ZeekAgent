"""Project durable browser observations without repeating complete page trees."""

from copy import deepcopy
from difflib import unified_diff
from typing import Any

from pydantic import JsonValue

from zeekagent.domain.serialization import canonical_json


def project_browser_report(
    report: dict[str, Any], *, review: bool = False, include_latest_snapshot: bool = False
) -> dict[str, Any]:
    projected = deepcopy(report)
    retained_snapshot = None
    if review and include_latest_snapshot:
        for step in projected.get("steps", []):
            if not isinstance(step, dict):
                continue
            for snapshot in step.get("snapshots", []):
                if (
                    isinstance(snapshot, dict)
                    and isinstance(snapshot.get("artifact_id"), str)
                    and isinstance(snapshot.get("text"), str)
                    and snapshot.get("complete") is True
                ):
                    retained_snapshot = snapshot
    base: tuple[int, int, str] | None = None
    for index, step in enumerate(projected.get("steps", [])):
        if not isinstance(step, dict):
            continue
        for snapshot_index, snapshot in enumerate(step.get("snapshots", [])):
            if not isinstance(snapshot, dict):
                continue
            text = snapshot.get("text")
            if not isinstance(snapshot.get("artifact_id"), str):
                continue
            if review:
                if snapshot is not retained_snapshot and (
                    isinstance(text, str) or isinstance(snapshot.get("unified_diff"), str)
                ):
                    for key in ("text", "unified_diff", "base_step", "base_snapshot"):
                        snapshot.pop(key, None)
                    snapshot["text_in_artifact"] = True
                continue
            if isinstance(text, str) and snapshot.get("complete") is True:
                if base is not None and base[0] != index:
                    delta = "".join(
                        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                        for line in unified_diff(
                            base[2].splitlines(keepends=True),
                            text.splitlines(keepends=True),
                            fromfile=f"step-{base[0]}",
                            tofile=f"step-{index}",
                        )
                    )
                    reference: dict[str, JsonValue] = {
                        "base_step": base[0],
                        "base_snapshot": base[1],
                        "unified_diff": delta,
                    }
                    if len(canonical_json(reference)) + 128 < len(text):
                        snapshot.pop("text")
                        snapshot.update(reference)
                        continue
                base = index, snapshot_index, text
    if projected != report or retained_snapshot is not None:
        projected["snapshot_representation"] = (
            "The last complete page tree is retained at its observed step; other trees remain "
            "in linked artifacts. Every action, result and failure is retained. Observed refs "
            "do not authorize stale refs or new actions."
            if retained_snapshot is not None
            else "Page trees remain in the linked artifacts; every action, result and failure is "
            "retained here. Inspect a tree when its contents are needed to assess coverage."
            if review
            else "Snapshots use complete text or exact unified diffs against base_step in this "
            "report (zero-based step and snapshot). Full trees remain in artifacts. Refs belong "
            "only to their "
            "observed page state; retained text does not authorize stale refs or new actions."
        )
    return projected
