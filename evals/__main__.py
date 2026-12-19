"""Run with python -m zeekagent.evaluation; live execution is always opt-in."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

import httpx

from zeekagent.evaluation.runners.runner import Runner, local_url, run_suite
from zeekagent.evaluation.scoring.reports import compare
from zeekagent.evaluation.suites.cases import CASES


async def execute(args: argparse.Namespace) -> dict[str, Any]:
    async with httpx.AsyncClient(
        base_url=local_url(args.url),
        timeout=30,
        trust_env=False,
        follow_redirects=False,
    ) as client:
        return await run_suite(
            Runner(client, args.model_ref, args.timeout_seconds),
            await asyncio.to_thread(args.work_root.resolve),
            args.cases,
            args.repeats,
            args.label,
            args.conditions,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Opt-in local coding evaluation (executes code).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List reproducible evaluation cases without calling a model")
    run = commands.add_parser(
        "run", help="Call a configured model and execute generated Python locally"
    )
    run.add_argument("--url", required=True, type=local_url)
    run.add_argument("--model-ref", required=True)
    run.add_argument(
        "--work-root", required=True, type=Path, help="New directory; never overwritten"
    )
    run.add_argument("--label", required=True, help="Service build/revision label")
    run.add_argument(
        "--conditions", required=True, help="Same model, effort and settings for comparison"
    )
    run.add_argument("--cases", nargs="+", choices=list(CASES), default=list(CASES))
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument("--timeout-seconds", type=float, default=600)
    comparison = commands.add_parser("compare", help="Compare complete reports of the same suite")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("enhanced", type=Path)
    for command in (run, comparison):
        command.add_argument("--output", required=True, type=Path, help="New report file")
    args = parser.parse_args()
    if args.command == "list":
        print(
            json.dumps(
                [{"id": case.id, "prompt": case.prompt} for case in CASES.values()], indent=2
            )
        )
        return
    # Reserve the destination before any service mutation; do not overwrite prior evidence.
    with args.output.open("x", encoding="utf-8") as output:
        try:
            if args.command == "run":
                result = asyncio.run(execute(args))
            else:
                result = compare(
                    json.loads(args.baseline.read_text(encoding="utf-8")),
                    json.loads(args.enhanced.read_text(encoding="utf-8")),
                )
            json.dump(result, output, indent=2)
            output.write("\n")
        except BaseException as error:
            json.dump({"incomplete": True, "error": type(error).__name__}, output)
            raise


if __name__ == "__main__":
    main()
