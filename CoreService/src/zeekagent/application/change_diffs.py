"""Deterministic tree differences and per-path baseline advancement."""

from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Literal

from pydantic import JsonValue

from zeekagent.domain.changes import ChangeFile, FileState
from zeekagent.domain.file_snapshots import FileManifest, SnapshotFile
from zeekagent.domain.serialization import content_digest


def manifest_states(manifest: FileManifest) -> dict[str, FileState]:
    states = {path: FileState(kind="directory") for path in manifest.directories}
    for entry in manifest.files:
        states[entry.path] = FileState(
            kind="file",
            digest=entry.digest,
            byte_length=entry.byte_length,
            executable=entry.executable,
        )
    for path in list(states):
        parts = path.split("/")
        for index in range(1, len(parts)):
            states.setdefault("/".join(parts[:index]), FileState(kind="directory"))
    return states


def states_manifest(states: dict[str, FileState]) -> FileManifest:
    files = []
    for path, value in sorted(states.items()):
        if value.kind == "file":
            assert (
                value.digest is not None
                and value.byte_length is not None
                and value.executable is not None
            )
            files.append(
                SnapshotFile(
                    path=path,
                    digest=value.digest,
                    byte_length=value.byte_length,
                    executable=value.executable,
                )
            )
    return FileManifest(
        files=tuple(files),
        directories=tuple(
            sorted(path for path, value in states.items() if value.kind == "directory")
        ),
    )


def binary_content(data: bytes) -> bool:
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        return True
    return any(ord(char) < 32 and char not in "\t\r\n" for char in text)


def describe_changes(
    before: FileManifest, after: FileManifest, read: Callable[[str, int], bytes]
) -> list[ChangeFile]:
    old, new = manifest_states(before), manifest_states(after)
    removed: dict[str, list[str]] = defaultdict(list)
    added: dict[str, list[str]] = defaultdict(list)
    for path in old.keys() - new.keys():
        if old[path].kind == "file":
            removed[str(old[path].digest)].append(path)
    for path in new.keys() - old.keys():
        if new[path].kind == "file":
            added[str(new[path].digest)].append(path)
    renames = {
        added[digest][0]: paths[0]
        for digest, paths in removed.items()
        if len(paths) == 1 and len(added.get(digest, [])) == 1
    }
    renamed_sources = set(renames.values())
    changes = []
    for path in sorted(old.keys() | new.keys()):
        if path in renamed_sources or old.get(path) == new.get(path):
            continue
        old_path = renames.get(path)
        prior, desired = old.get(old_path or path), new.get(path)
        kind: Literal["rename", "add", "delete", "modify"] = (
            "rename"
            if old_path
            else "add"
            if prior is None
            else "delete"
            if desired is None
            else "modify"
        )
        is_binary = any(
            binary_content(read(state.digest, state.byte_length))
            for state in (prior, desired)
            if state
            and state.kind == "file"
            and state.digest is not None
            and state.byte_length is not None
        )
        key: dict[str, JsonValue] = {
            "path": path,
            "old_path": old_path,
            "before": prior.model_dump(mode="json") if prior else None,
            "after": desired.model_dump(mode="json") if desired else None,
        }
        changes.append(
            ChangeFile(
                id="change_" + content_digest(key)[7:],
                path=path,
                old_path=old_path,
                kind=kind,
                before_hash=prior.digest if prior else None,
                after_hash=desired.digest if desired else None,
                binary=is_binary,
                before_state=prior,
                after_state=desired,
            )
        )
    by_path = {item.path: item for item in changes}
    for item in changes:
        dependencies: set[str] = set()
        if item.after_state is not None:
            parts = item.path.split("/")
            for index in range(1, len(parts)):
                parent = by_path.get("/".join(parts[:index]))
                if parent and parent.after_state and parent.after_state.kind == "directory":
                    dependencies.add(parent.id)
        if (
            item.before_state
            and item.before_state.kind == "directory"
            and (item.after_state is None or item.after_state.kind != "directory")
        ):
            dependencies.update(
                child.id
                for child in changes
                if (child.old_path or child.path).startswith(item.path + "/")
            )
        item.dependency_file_ids = sorted(dependencies)
    return changes


def target_states(files: Iterable[ChangeFile]) -> dict[str, FileState | None]:
    result: dict[str, FileState | None] = {}
    for item in files:
        result[item.old_path or item.path] = item.before_state
        if item.old_path:
            result[item.path] = None
    return result


def advance_baseline(manifest: FileManifest, files: Iterable[ChangeFile]) -> FileManifest:
    states = manifest_states(manifest)
    for item in files:
        if item.old_path:
            states.pop(item.old_path, None)
        if item.after_state is None:
            states.pop(item.path, None)
        else:
            states[item.path] = item.after_state
    return states_manifest(states)
