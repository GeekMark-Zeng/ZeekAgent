"""Exact bytes, bounded pages, strict encodings, and file digest preconditions."""

import base64

import pytest
from pydantic import ValidationError

from zeekagent.domain.encoded_files import EncodedReadFileInput, EncodedWriteFileInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.integrations.encoded_files import read_encoded_file
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.integrations.file_writes import FileWrites
from zeekagent.persistence.blobs import BlobStore, content_digest
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.workspace_git import CaptureControl


@pytest.fixture
def files(tmp_path):
    root = tmp_path / "copy"
    root.mkdir()
    return ReadOnlyFiles(root)


def write(files, name, arguments):
    store = SnapshotContentStore(BlobStore(files.root.parent / "data", max_bytes=8 * 1024 * 1024))
    writes = FileWrites(files, store)
    control = CaptureControl(10)
    prepared = writes.prepare(name, arguments, control)
    writes.check(prepared, control)
    writes.apply(prepared, control)
    return prepared


def read(files, **arguments):
    return read_encoded_file(
        files,
        EncodedReadFileInput(path="file.bin", encoding="base64", **arguments),
        CaptureControl(10),
    )


def test_byte_pages_preserve_all_byte_values_and_whole_file_digest(files):
    data = bytes(range(256)) * 260
    (files.root / "file.bin").write_bytes(data)
    first = read(files)
    assert len(base64.b64decode(first["content"])) == 32768
    assert first["next_offset"] == 32768
    second = read(files, offset=first["next_offset"], expected_digest=first["digest"])
    third = read(files, offset=second["next_offset"], expected_digest=first["digest"])
    assert b"".join(base64.b64decode(page["content"]) for page in (first, second, third)) == data
    assert third["next_offset"] is None
    assert {page["digest"] for page in (first, second, third)} == {content_digest(data)}
    assert all(page["byte_length"] == len(data) for page in (first, second, third))


def test_later_page_rejects_changed_file_instead_of_mixing_versions(files):
    (files.root / "file.bin").write_bytes(b"first")
    first = read(files, max_bytes=2)
    (files.root / "file.bin").write_bytes(b"other")
    with pytest.raises(ServiceError) as error:
        read(files, offset=2, expected_digest=first["digest"])
    assert error.value.code == ErrorCode.MERGE_CONFLICT


@pytest.mark.parametrize("data", [b"", b"\x00\xff"])
def test_end_of_file_page_is_empty_and_has_no_next_offset(files, data):
    (files.root / "file.bin").write_bytes(data)
    result = read(files, offset=len(data))
    assert result["content"] == ""
    assert result["offset"] == len(data)
    assert result["next_offset"] is None
    with pytest.raises(ServiceError) as error:
        read(files, offset=len(data) + 1)
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_smaller_output_limit_bounds_encoded_page_without_losing_bytes(files):
    files.max_output_bytes = 8
    (files.root / "file.bin").write_bytes(b"abcdefgh")
    result = read(files)
    assert result["content"] == base64.b64encode(b"abcdef").decode()
    assert result["next_offset"] == 6


def test_byte_read_obeys_whole_file_limit_even_for_a_small_page(files):
    files.max_file_bytes = 4
    (files.root / "file.bin").write_bytes(b"12345")
    with pytest.raises(ServiceError) as error:
        read(files, max_bytes=1)
    assert error.value.code == ErrorCode.CAPACITY_EXCEEDED


@pytest.mark.parametrize(
    "arguments",
    [
        {"encoding": "utf-8", "offset": 0},
        {"encoding": "base64", "start_line": 1},
        {"encoding": "base64", "max_lines": 200},
        {"encoding": "base64", "max_bytes": 0},
        {"encoding": "base64", "offset": True},
        {"encoding": "base64", "max_bytes": 32769},
    ],
)
def test_read_schema_rejects_mixed_or_invalid_pagination(arguments):
    with pytest.raises(ValidationError):
        EncodedReadFileInput(path="file.bin", **arguments)


@pytest.mark.parametrize(
    "data",
    [b"", bytes(range(256)), b"\xef\xbb\xbftext\r\n", b"\x00" * (4 * 1024 * 1024)],
    ids=["empty", "all-bytes", "bom-crlf", "maximum-size"],
)
def test_base64_creation_preserves_exact_bytes_including_maximum_size(files, data):
    args = EncodedWriteFileInput(
        path="nested/file.bin", content=base64.b64encode(data).decode(), encoding="base64"
    ).model_dump()
    prepared = write(files, "write_file", args)
    assert (files.root / "nested/file.bin").read_bytes() == data
    assert prepared.after.digest == content_digest(data)
    assert prepared.after.byte_length == len(data)


@pytest.mark.parametrize(
    "content", ["AA", "AA===", "AB==", "AA==\n", "_w==", "\u4e2d", "!", "A==="]
)
def test_noncanonical_base64_never_changes_existing_file(files, content):
    (files.root / "file.bin").write_bytes(b"old")
    with pytest.raises(ServiceError) as error:
        write(
            files,
            "write_file",
            {
                "path": "file.bin",
                "content": content,
                "encoding": "base64",
                "expected_digest": content_digest(b"old"),
            },
        )
    assert error.value.code == ErrorCode.INVALID_REQUEST
    assert (files.root / "file.bin").read_bytes() == b"old"


@pytest.mark.parametrize("data", [b"12345", b"1234567"])
def test_base64_replacement_obeys_decoded_size_limit_before_write(files, data):
    files.max_file_bytes = 4
    with pytest.raises(ServiceError) as error:
        write(
            files,
            "write_file",
            {
                "path": "new.bin",
                "content": base64.b64encode(data).decode(),
                "encoding": "base64",
            },
        )
    assert error.value.code == ErrorCode.CAPACITY_EXCEEDED
    assert not (files.root / "new.bin").exists()


def test_utf8_default_preserves_existing_text_behavior(files):
    data = "\ufeff\u4e2d\u6587\r\n"
    write(files, "write_file", {"path": "text.txt", "content": data})
    result = read_encoded_file(files, EncodedReadFileInput(path="text.txt"), CaptureControl(10))
    assert (files.root / "text.txt").read_bytes() == data.encode()
    assert result["text"] == "\u4e2d\u6587\r\n"
    assert result["digest"] == content_digest(data.encode())
