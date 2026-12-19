"""Immutable content manifests, independent of filesystem capture policy."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from zeekagent.domain.serialization import canonical_json

Digest = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]


def validate_snapshot_path(value: str) -> str:
    """Accept relative manifest keys, never host filesystem paths."""
    parts = value.split("/")
    if (
        not value
        or "\\" in value
        or ":" in value
        or "\x00" in value
        or any(part in {"", ".", ".."} for part in parts)
        or any(part.casefold() == ".git" for part in parts)
    ):
        raise ValueError("Snapshot paths must be relative keys without Git metadata.")
    return value


class ImmutableManifestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class SnapshotBlob(ImmutableManifestModel):
    digest: Digest
    byte_length: Annotated[int, Field(ge=0)]


class SnapshotFile(SnapshotBlob):
    path: str
    executable: bool = False

    _validate_path = field_validator("path")(validate_snapshot_path)


class FileManifest(ImmutableManifestModel):
    schema_version: Literal[1] = 1
    files: tuple[SnapshotFile, ...] = ()
    directories: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_tree(self) -> Self:
        file_paths = {entry.path for entry in self.files}
        directories = {validate_snapshot_path(path) for path in self.directories}
        if len(file_paths) != len(self.files) or len(directories) != len(self.directories):
            raise ValueError("Snapshot paths must be unique.")
        if file_paths & directories:
            raise ValueError("A snapshot path cannot be both a file and a directory.")
        for path in file_paths | directories:
            parts = path.split("/")
            if any("/".join(parts[:index]) in file_paths for index in range(1, len(parts))):
                raise ValueError("A snapshot file cannot contain another entry.")
        return self

    def canonical_bytes(self) -> bytes:
        value = self.model_dump(mode="json")
        value["files"] = [
            entry.model_dump(mode="json")
            for entry in sorted(self.files, key=lambda entry: entry.path)
        ]
        value["directories"] = sorted(self.directories)
        return canonical_json(value).encode("utf-8")
