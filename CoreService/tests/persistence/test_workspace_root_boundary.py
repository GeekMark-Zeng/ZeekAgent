"""An explicitly selected subdirectory has its own snapshot ignore boundary."""

from tests.persistence.test_workspace_capture import capture, init_git, setup


def test_explicit_workspace_ignores_no_files_due_to_an_ancestor_repository(tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    init_git(parent)
    (parent / ".gitignore").write_text("project/\n")
    root, store, engine = setup(parent)
    (root / ".gitignore").write_text("*.tmp\n")
    (root / "app.js").write_bytes(b"export const value = 42;\n")
    (root / "ignored.tmp").write_bytes(b"ignored")
    (root / ".env").write_bytes(b"secret")
    tree = capture(root, engine, expected_git=True)
    assert tree.repository.kind == "snapshot"
    assert {entry.path for entry in store.verify(tree.manifest).files} == {".gitignore", "app.js"}
    assert store.read_file(tree.manifest, "app.js") == b"export const value = 42;\n"
