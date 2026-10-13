"""Strict inputs for compare-and-swap file mutations."""

from typing import Annotated, Self

from pydantic import Field, StrictBool, model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Digest

FilePath = Annotated[str, Field(min_length=1, max_length=4096)]
FileContent = Annotated[str, Field(max_length=4 * 1024 * 1024)]
EditMatch = Annotated[str, Field(min_length=1, max_length=4 * 1024 * 1024)]
WRITE_TOOLS = frozenset({"write_file", "edit_file", "delete_file", "delete_directory"})


class WriteFileInput(StrictModel):
    path: FilePath
    content: FileContent
    expected_digest: Digest | None = None


class FileTextEdit(StrictModel):
    old_text: EditMatch
    new_text: FileContent
    replace_all: StrictBool = False


class BatchedEditFileInput(StrictModel):
    """Apply an ordered batch atomically, including single-element edits."""

    path: FilePath
    expected_digest: Digest
    edits: Annotated[list[FileTextEdit], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def bound_batch_size(self) -> Self:
        characters = sum(len(edit.old_text) + len(edit.new_text) for edit in self.edits)
        if characters > 8 * 1024 * 1024:
            raise ValueError("The combined edit text exceeds 8 MiB of characters.")
        return self


class DeleteFileInput(StrictModel):
    path: FilePath
    expected_digest: Digest


class DeleteDirectoryInput(StrictModel):
    path: FilePath
    expected_digest: Digest | None = None
