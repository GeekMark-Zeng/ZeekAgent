"""Private command output is fully inventoried before finite file publication."""

import os

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.working_copies import WorkingCopySettings
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.persistence.workspace_git import CaptureControl
from zeekagent.modules.storage.internal.persistence.blobs import BlobStore
from zeekagent.modules.storage.internal.persistence.file_snapshots import SnapshotContentStore


def capture(tmp_path, root, **limits):
    from zeekagent.modules.capabilities.processes.internal.integrations.command_capture import (
        capture_command_output,
    )

    store = SnapshotContentStore(BlobStore(tmp_path / "store", 4 * 1024 * 1024))
    tree = capture_command_output(
        store, WorkingCopySettings(**limits), CaptureControl(10), ReadOnlyFiles(root)
    )
    return store, store.verify(tree.manifest)


def test_private_capture_includes_files_hidden_by_ignore_rules_and_default_exclusions(tmp_path):
    root = tmp_path / "private"
    root.mkdir()
    contents = {
        ".gitignore": "hidden.txt\nnode_modules/\n.cache/\n",
        "hidden.txt": "undeclared source",
        "node_modules/package/index.js": "generated module",
        ".cache/source.js": "generated cache",
        "generated/output.txt": "excluded by project",
        ".env": "private generated data",
    }
    for path, data in contents.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data.encode())
    store, manifest = capture(tmp_path, root, exclude=["generated/"])
    assert {item.path for item in manifest.files} == contents.keys()
    for item in manifest.files:
        assert store.blobs.read(item.digest, item.byte_length) == contents[item.path].encode()


@pytest.mark.parametrize("kind", ["git-directory", "git-file", "hardlink", "symlink"])
def test_private_capture_rejects_git_metadata_and_file_aliases(tmp_path, kind):
    root = tmp_path / "private"
    root.mkdir()
    if kind == "git-directory":
        (root / ".git").mkdir()
    elif kind == "git-file":
        (root / ".git").write_text("gitdir: ../outside")
    else:
        target = tmp_path / "outside.txt"
        target.write_text("outside")
        if kind == "hardlink":
            os.link(target, root / "alias.txt")
        else:
            try:
                (root / "alias.txt").symlink_to(target)
            except OSError:
                pytest.skip("Symbolic link creation is unavailable on this test host.")
    with pytest.raises(ServiceError, match="metadata|links|regular"):
        capture(tmp_path, root)


@pytest.mark.parametrize(
    "limits",
    [
        {"max_files": 1},
        {"max_file_bytes": 2},
        {"max_total_bytes": 5},
    ],
)
def test_private_capture_enforces_configured_resource_limits(tmp_path, limits):
    root = tmp_path / "private"
    root.mkdir()
    (root / "one.txt").write_bytes(b"1234")
    (root / "two.txt").write_bytes(b"5678")
    with pytest.raises(ServiceError, match="limit"):
        capture(tmp_path, root, **limits)
