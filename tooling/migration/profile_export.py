"""Offline export of a stopped database copy and a separate allowlisted asset copy."""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tooling.migration.checkpoint_archive import (
    FRAMEWORK,
    REVISION,
    _check_copy,
    export_checkpoints,
)
from tooling.migration.checkpoint_blocks import BlockWriter
from tooling.migration.profile_records import files, stream
from tooling.migration.profile_source import check_assets, directory, ensure_capacity, normalize
from zeekagent.domain.serialization import canonical_json

FORMAT = "zeekagent.profile-transfer.v2"


def _flush(out) -> None:
    out.flush()
    os.fsync(out.fileno())


def export_profile(source: Path, assets: Path, destination: Path) -> str:
    """Return a manifest digest over a different channel than the package contents."""
    check_assets(assets)
    parent = directory(destination.parent)
    if (
        not destination.name
        or destination.name.endswith((" ", "."))
        or ":" in destination.name
        or os.path.lexists(destination)
        or destination.is_relative_to(assets)
        or source.is_relative_to(assets)
    ):
        raise ValueError("Choose a new transfer directory outside both inputs")
    with tempfile.TemporaryDirectory(prefix="migration-", dir=parent) as scratch:
        protected = Path(scratch)
        directory(protected)
        package = protected / "package"
        package.mkdir()
        with normalize(source, protected) as staged:
            ensure_capacity(package, staged.path.stat().st_size)
            with (
                (package / "checkpoints.ndjson").open("xb") as out,
                (package / "checkpoints.blocks").open("xb") as storage,
            ):
                blocks = BlockWriter(storage)
                graph = export_checkpoints(staged.path, out, blocks)
                _flush(storage)
                _flush(out)
            with closing(
                sqlite3.connect(staged.path.as_uri() + "?mode=ro&immutable=1", uri=True)
            ) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA query_only=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                with (package / "entities.ndjson").open("xb") as out:
                    data = stream(db, out)
                    _flush(out)
                assets_index = files(db, assets, package)
            if graph["source_sha256"] != _check_copy(staged.path):
                raise ValueError("The prepared database changed during export")
            manifest = {
                "format": FORMAT,
                "source_revision": staged.revision,
                "source_sha256": staged.original_digest,
                "maintenance": list(staged.maintenance),
                "target_revision": REVISION,
                "framework": FRAMEWORK,
                "graph": graph,
                "graph_storage": blocks.metadata(),
                "entities": data,
                "files": assets_index,
            }
            encoded = canonical_json(manifest).encode()
            with (package / "manifest.json").open("xb") as out:
                out.write(encoded)
                _flush(out)
        if os.path.lexists(destination):
            raise ValueError("The transfer destination changed")
        package.rename(destination)
        return hashlib.sha256(encoded).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stopped-copy", type=Path, required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        sha256 = export_profile(args.stopped_copy, args.assets, args.output)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(f"Offline export stopped safely ({type(error).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps({"manifest_sha256": sha256}))


if __name__ == "__main__":
    main()
