"""Project durable browser observations without repeating complete page trees."""

from copy import deepcopy
from difflib import unified_diff
from typing import Any

from pydantic import JsonValue

from zeekagent.domain.serialization import canonical_json


def project_browser_report(report: dict[str, Any], *, review: bool = False) -> dict[str, Any]:
    projected = deepcopy(report)
    base: tuple[int, int, str] | None = None
    for index, step in enumerate(projected.get("steps", [])):
        if not isinstance(step, dict):
            continue
        for snapshot_index, snapshot in enumerate(step.get("snapshots", [])):
            if not isinstance(snapshot, dict):
                continue
            text = snapshot.get("text")
            if not isinstance(text, str) or not isinstance(snapshot.get("artifact_id"), str):
                continue
            if review:
                snapshot.pop("text")
                snapshot["text_in_artifact"] = True
            elif snapshot.get("complete") is True:
                if (
                    base is not None
                    and base[0] != index
                    and (base[2] == text or base[2].endswith("\n") and text.endswith("\n"))
                ):
                    delta = "".join(
                        unified_diff(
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
    if projected != report:
        projected["snapshot_representation"] = (
            "Page trees remain in the linked artifacts; every action, result and failure is "
            "retained here. Inspect a tree when its contents are needed to assess coverage."
            if review
            else "Snapshots use complete text or exact unified diffs against base_step in this "
            "report (zero-based step and snapshot). Full trees remain in artifacts. Refs belong "
            "only to their "
            "observed page state; retained text does not authorize stale refs or new actions."
        )
    return projected
