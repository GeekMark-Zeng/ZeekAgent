"""Export JSON Schema for durable events, policy, evidence and capability inputs."""

import argparse
import json
from pathlib import Path

from pydantic import BaseModel

from zeekagent.domain.browser_tools import BrowserCall
from zeekagent.domain.events import EventPosition, StoredEvent
from zeekagent.domain.file_tools import FileTextEdit
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.runs import CheckpointRef
from zeekagent.domain.tool_permissions import RunExecutionLimit
from zeekagent.domain.verification import VerificationReport

MODELS: dict[str, type[BaseModel]] = {
    "events/position": EventPosition,
    "events/stored-event": StoredEvent,
    "runtime/harness": HarnessPolicy,
    "runtime/checkpoint": CheckpointRef,
    "runtime/execution-limit": RunExecutionLimit,
    "tools/browser-call": BrowserCall,
    "tools/file-text-edit": FileTextEdit,
    "schemas/verification-report": VerificationReport,
}


def schema(model: type[BaseModel]) -> dict[str, object]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **model.model_json_schema(mode="validation"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[2] / "contracts"
    changed = []
    for name, model in MODELS.items():
        target = base / (name + ".schema.json")
        source = json.dumps(schema(model), indent=2, sort_keys=True) + "\n"
        if args.check:
            if not target.is_file() or target.read_text(encoding="utf-8") != source:
                changed.append(name)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8", newline="\n")
    if changed:
        parser.error("Runtime contract drift: " + ", ".join(changed))
    print(f"Verified {len(MODELS)} runtime schemas.")


if __name__ == "__main__":
    main()
