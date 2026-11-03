"""Identify missing local assets in a changed static page without running application code."""

import re
from html.parser import HTMLParser
from pathlib import PurePosixPath

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.modules.contracts.api.snapshots import SnapshotWriter


class _EntryAssets(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.relative: set[str] = set()
        self.base_url = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "base" and values.get("href"):
            self.base_url = True
        if tag == "script":
            asset = values.get("src")
        elif tag == "link" and "stylesheet" in (values.get("rel") or "").lower().split():
            asset = values.get("href")
        else:
            return
        path = (asset or "").partition("?")[0].partition("#")[0].removeprefix("./")
        if re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*\.(?:css|m?js)", path, re.IGNORECASE):
            if not {".", ".."} & set(path.split("/")):
                self.relative.add(path)


def missing_entry_assets(
    store: SnapshotWriter, manifest: FileManifest, changed: list[str]
) -> dict[str, list[str]]:
    entries = {item.path: item for item in manifest.files}
    missing = {}
    for path in changed:
        key = PurePosixPath(path)
        entry = entries.get(path)
        if (
            key.name.lower() not in {"index.html", "index.htm"}
            or not entry
            or entry.byte_length > 262144
        ):
            continue
        data = store.blobs.read(entry.digest, entry.byte_length)
        parser = _EntryAssets()
        try:
            parser.feed(data.decode("utf-8-sig"))
            parser.close()
        except (UnicodeError, ValueError, AssertionError):
            # Incomprehensible markup is left to normal verification.
            continue
        if not parser.base_url:
            absent = sorted(
                str(key.parent / resource)
                for resource in parser.relative
                if str(key.parent / resource) not in entries
            )
            if absent:
                missing[path] = absent
    return missing
