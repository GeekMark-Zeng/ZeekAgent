"""Replay the sealed projects with the native service, isolated worker and evidence checker."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from tests.compatibility.native_service import ROOT
from tests.evaluation.tide.test_paired_touch import CONTRACT, SEALED, action, journey, propose

LUMEN = {
    "app.js": "9f909e45f50ffa61a25e444225c057a2dff069c56b832a36443a7504aa160036",
    "core.js": "d8cc9ba27de6105ad4dc0bc5ee4a2bdfff6fcfef8f1cd7555d146f4aad1007b0",
    "index.html": "be6f6ff6cd431b36834030219b85fb377602de99f7f53c9ff510a24e3c74fa55",
    "styles.css": "2bf998377da48c6a1aefb81b46abf04805f306d897500737c35605ec19bd4527",
}
VIEWPORTS = [("desktop", 1280, 800), ("narrow", 390, 844)]
SEALED_FOLDERS = {"1679c7": "e4b9e5", "f9402c": "a9a78f"}


def select_inputs(parent: Path, sample: str, manifest: dict[str, str], output: Path) -> None:
    """Only read regular, known inputs of this exact archive. No launch from the source root."""
    source = parent / sample
    assert source.resolve(strict=True) == source
    output.mkdir(parents=True)
    for name, expected in manifest.items():
        origin = source / name
        assert (
            origin.resolve(strict=True) == origin
            and origin.is_relative_to(source)
            and ".." not in origin.parts
        )
        content = origin.read_bytes()
        assert hashlib.sha256(content).hexdigest() == expected
        target = output / name
        target.parent.mkdir(exist_ok=True)
        with target.open("xb") as stream:
            stream.write(content)


def fixed_entry(paths, calls, mode):
    return dict(
        engine="chromium",
        entry_mode=mode,
        entry_path="index.html",
        input_paths=sorted(paths),
        calls=calls,
    )


def board(width, height):
    geometry = action("check_viewport", width=width, height=height, no_horizontal_overflow=True)
    calls = [action("resize", width=width, height=height), geometry]
    for label, days in [("Research", 2), ("Design", 3), ("Build", 4)]:
        calls.extend(
            [
                action("click", target="#new-task-btn"),
                action("type", target="#task-title", text=label),
                action("type", target="#task-duration", text=str(days)),
                action("click", target="#task-form button[type=submit]"),
            ]
        )
    for first, last in [("Research", "Design"), ("Design", "Build")]:
        calls.extend(
            [
                action("select_option", target="#prerequisite-select", labels=[first]),
                action("select_option", target="#dependent-select", labels=[last]),
                action("click", target="#connect-form button[type=submit]"),
            ]
        )
    names = action(
        "verify_list_visible",
        target="#connection-list",
        item_role="button",
        items=["Remove Research to Design connection", "Remove Design to Build connection"],
    )
    duration = action(
        "verify_expression",
        function="()=>Number.parseInt(document.querySelector('#critical-duration').textContent,10)",
        expected=9,
    )
    positions = [len(calls), len(calls) + 1, len(calls) + 3, len(calls) + 4]
    calls.extend([names, duration, action("reload"), names, duration, geometry])
    return fixed_entry(LUMEN, calls, "file"), positions


def produce(directory: Path, archive: Path, project: str) -> None:
    cases = []
    proposals = []
    if project == "tide":
        contracts = json.loads(CONTRACT.read_bytes())
        for sample, original in contracts.items():
            (entry,) = [
                row for row in json.loads(SEALED.read_bytes())["runs"] if row["sample"] == sample
            ]
            assert entry["pair"] == "P4" and entry["run"] == original["source_run_prefix"]
            files = {
                name: digest.removeprefix("sha256:") for name, digest in entry["files"].items()
            }
            canonical = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
            assert hashlib.sha256(canonical).hexdigest() == entry["frozen_manifest_sha256"]
            inputs = sorted(
                name
                for name in files
                if name.endswith((".html", ".mjs", ".css", ".json"))
                and not name.endswith(".test.mjs")
            )
            for view, width, height in VIEWPORTS:
                part = directory / f"sample-{len(cases)}"
                source = (
                    sample
                    if (archive / sample).is_dir()
                    else f"tide-repair-1216/{SEALED_FOLDERS[sample]}/project"
                )
                select_inputs(archive, source, files, part / "input")
                calls, pairs, taps = journey(width, height)
                check, report = propose(entry, view, "archived", inputs, pairs, taps)
                cases.append(fixed_entry(inputs, calls, "http"))
                proposals.append(
                    dict(
                        sample=sample,
                        viewport=view,
                        width=width,
                        height=height,
                        criteria=[
                            row.model_dump(mode="json") for row in check.outcome_requirements
                        ],
                        report=report.model_dump(mode="json"),
                        pairs=pairs,
                        inputs={key: files[key] for key in inputs},
                    )
                )
    else:
        for view, width, height in VIEWPORTS:
            part = directory / f"sample-{len(cases)}"
            select_inputs(archive, "LumenBoard-1204", LUMEN, part / "input")
            scenario, steps = board(width, height)
            cases.append(scenario)
            proposals.append(
                dict(
                    sample="lumen",
                    viewport=view,
                    width=width,
                    height=height,
                    steps=steps,
                    inputs=LUMEN,
                )
            )
    for name, content in [("scenarios", cases), ("proposals", proposals)]:
        (directory / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")


@pytest.mark.skipif(
    sys.platform != "win32" or not os.environ.get("ZEEK_NATIVE_ARCHIVE_ROOT"),
    reason="Requires the sealed projects, Windows and the installed offline Studio browser assets.",
)
@pytest.mark.parametrize("project", ["tide", "lumen"])
def test_sealed_browser_replay(project):
    base = ROOT / ".dev/studio-client/tmp/verification-replay"
    base.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base) as temporary:
        directory = Path(temporary)
        archive = Path(os.environ["ZEEK_NATIVE_ARCHIVE_ROOT"]).resolve(strict=True)
        produce(directory, archive, project)
        for package, suite, method in [
            ("zeekagent-api", "browser_electron", "sealed_browser_replay"),
            ("zeekagent-verification", "paired", "verify_original_observations"),
        ]:
            subprocess.run(
                [
                    "cargo",
                    "test",
                    "--offline",
                    "--locked",
                    *(["--release"] if os.environ.get("ZEEK_RELEASE") == "1" else []),
                    "-p",
                    package,
                    "--test",
                    suite,
                    "--",
                    "--ignored",
                    "--exact",
                    method,
                ],
                cwd=ROOT,
                env={**os.environ, "ZEEK_ARCHIVE_REPLAY": temporary},
                check=True,
            )
