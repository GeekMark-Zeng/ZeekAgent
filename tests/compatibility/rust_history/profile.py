"""Build a private handoff from the old framework, with no real transport."""

import asyncio
import json
import shutil
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.compatibility.rust_history.current26 import capture
from tooling.migration.profile_export import export_profile


def export_case(
    directory: Path, *, answer: bool = True, finished: bool = False, state: str = ""
) -> str:
    directory.mkdir()
    source = asyncio.run(capture(directory, answer=answer, finished=finished, state=state))
    assets = directory / "assets"
    assets.mkdir()
    shutil.copytree(directory / "profile" / "blobs", assets / "blobs")
    shutil.copyfile(directory / "profile" / "config.yaml", assets / "config.yaml")
    agents = directory / "profile" / "agents"
    if agents.exists():
        shutil.copytree(agents, assets / "agents")
    digest = export_profile(source, assets, directory / "package")
    (directory / "transfer.sha256").write_text(digest, encoding="ascii")
    return digest


def export_revisions(root: Path) -> None:
    from tests.compatibility.rust_history.test_profile import _copy

    for revision in range(10, 27):
        directory = root / str(revision)
        directory.mkdir()
        source = _copy(directory, revision)
        digest = export_profile(source, directory / "assets", directory / "package")
        (directory / "transfer.sha256").write_text(digest, encoding="ascii")


if __name__ == "__main__":
    if "--all-revisions" in sys.argv:
        export_revisions(Path(sys.argv[1]))
    else:
        state = next(
            (
                word
                for word in sys.argv[2:]
                if word in {"paused", "waiting_input", "waiting_approval", "recovery_required"}
            ),
            "",
        )
        print(
            json.dumps(
                {
                    "manifest_sha256": export_case(
                        Path(sys.argv[1]),
                        finished="--finished" in sys.argv,
                        answer=state != "waiting_input",
                        state=state,
                    )
                }
            )
        )
