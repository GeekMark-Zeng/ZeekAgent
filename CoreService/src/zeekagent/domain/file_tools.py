"""Strict inputs for compare-and-swap file mutations."""

from typing import Annotated

from pydantic import Field, StrictBool

from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Digest

FilePath = Annotated[str, Field(min_length=1, max_length=4096)]
FileContent = Annotated[str, Field(max_length=4 * 1024 * 1024)]
WRITE_TOOLS = frozenset({"write_file", "edit_file", "delete_file", "delete_directory"})


class WriteFileInput(StrictModel):
    path: FilePath
    content: FileContent
    expected_digest: Digest | None = None


class EditFileInput(StrictModel):
    path: FilePath
    old_text: Annotated[str, Field(min_length=1, max_length=4 * 1024 * 1024)]
    new_text: FileContent
    expected_digest: Digest
    replace_all: StrictBool = False


class DeleteFileInput(StrictModel):
    path: FilePath
    expected_digest: Digest


class DeleteDirectoryInput(StrictModel):
    path: FilePath
    expected_digest: Digest | None = None
