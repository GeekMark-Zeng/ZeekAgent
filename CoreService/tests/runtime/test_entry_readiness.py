"""A handoff hint only inspects changed entries and literal project-local dependencies."""

from hashlib import sha256
from types import SimpleNamespace

from zeekagent.domain.file_snapshots import FileManifest, SnapshotFile
from zeekagent.modules.agent.internal.delivery.entry_readiness import missing_entry_assets


def test_static_entry_check_reads_only_admitted_entries_and_ignores_ambiguous_urls():
    data = {
        "site/index.html": b'<link rel="stylesheet" href="./existing.css?v=2">'
        b'<script src="missing.js"></script><script src="../foreign.js"></script>'
        b'<script src="/virtual.js"></script><script src="https://remote.test/app.js"></script>',
        "site/existing.css": b"",
        "built/index.html": b'<script src="app.js"></script><base href="/generated/">',
        "other/index.html": b'<script src="private.js"></script>',
    }
    entries = tuple(
        SnapshotFile(path=path, digest="sha256:" + sha256(body).hexdigest(), byte_length=len(body))
        for path, body in data.items()
    )
    allowed = {"site/index.html", "built/index.html"}
    blobs = {item.digest: data[item.path] for item in entries if item.path in allowed}
    store = SimpleNamespace(blobs=SimpleNamespace(read=lambda digest, length: blobs[digest]))
    manifest = FileManifest(files=entries, directories=("site", "built", "other"))
    assert missing_entry_assets(store, manifest, sorted(allowed)) == {
        "site/index.html": ["site/missing.js"],
    }
