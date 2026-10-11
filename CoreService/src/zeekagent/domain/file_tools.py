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


class EditFileInput(StrictModel):
    path: FilePath
    old_text: EditMatch
    new_text: FileContent
    expected_digest: Digest
    replace_all: StrictBool = False


class FileTextEdit(StrictModel):
    old_text: EditMatch
    new_text: FileContent
    replace_all: StrictBool = False


class BatchedEditFileInput(StrictModel):
    """Version 36 accepts one legacy edit or one atomic, ordered batch."""

    path: FilePath
    expected_digest: Digest
    edits: Annotated[list[FileTextEdit], Field(min_length=1, max_length=64)] | None = None
    old_text: EditMatch | None = None
    new_text: FileContent | None = None
    replace_all: StrictBool | None = None

    @model_validator(mode="after")
    def require_one_edit_form(self) -> Self:
        if self.edits is not None:
            if any(value is not None for value in (self.old_text, self.new_text, self.replace_all)):
                raise ValueError("Use edits or old_text/new_text/replace_all, never both forms.")
            characters = sum(len(edit.old_text) + len(edit.new_text) for edit in self.edits)
            if characters > 8 * 1024 * 1024:
                raise ValueError("The combined edit text exceeds 8 MiB of characters.")
        elif self.old_text is None or self.new_text is None:
            raise ValueError("Provide edits or both old_text and new_text.")
        return self


class DeleteFileInput(StrictModel):
    path: FilePath
    expected_digest: Digest


class DeleteDirectoryInput(StrictModel):
    path: FilePath
    expected_digest: Digest | None = None
