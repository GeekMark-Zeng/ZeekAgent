"""Project complete file and directory dependencies from immutable snapshot metadata."""

from zeekagent.domain.file_snapshots import FileManifest


def changed_paths_and_parents(changed: list[str]) -> set[str]:
    """A changed entry invalidates a dependency on that entry or any containing directory."""
    result: set[str] = set()
    for path in changed:
        while path and path not in result:
            result.add(path)
            path = path.rpartition("/")[0]
    return result


def closed_manifest(manifest: FileManifest, paths: list[str]) -> FileManifest | None:
    """Select exact files and complete directory trees, including empty directories."""
    indexed = {entry.path: entry for entry in manifest.files}
    known_directories = set(manifest.directories)
    for path in indexed:
        parts = path.split("/")
        known_directories.update("/".join(parts[:index]) for index in range(1, len(parts)))
    if (
        not paths
        or len(set(paths)) != len(paths)
        or any(
            path != "." and path not in indexed and path not in known_directories for path in paths
        )
    ):
        return None
    roots = [path for path in paths if path in known_directories]
    selected = {
        path
        for path in indexed
        if "." in paths or path in paths or any(path.startswith(root + "/") for root in roots)
    }
    directories = {
        "/".join(path.split("/")[:index])
        for path in selected | set(roots)
        for index in range(1, len(path.split("/")))
    }
    directories.update(
        path
        for path in known_directories
        if "." in paths or any(path == root or path.startswith(root + "/") for root in roots)
    )
    return FileManifest(
        files=tuple(indexed[path] for path in sorted(selected)),
        directories=tuple(sorted(directories)),
    )
