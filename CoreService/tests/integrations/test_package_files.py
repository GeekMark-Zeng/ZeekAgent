"""Package capture rejects traversal, links, collisions, and decompression overflow."""

import io
import stat
import zipfile

import pytest

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.files.internal.integrations.package_files import (
    archive_files,
    package_path,
    read_archive,
    read_directory,
)
from zeekagent.modules.capabilities.files.internal.persistence.workspace_git import CaptureControl


@pytest.mark.parametrize(
    "path",
    [
        "../escape",
        ".",
        ".GIT/config",
        "a/../../escape",
        "a\\escape",
        "C:/escape",
        "/escape",
        "a//b",
        "a/./b",
        "nul.txt",
        "a:stream",
        ".git/config",
        "x. /data",
    ],
)
def test_nonportable_package_path_is_rejected(path):
    with pytest.raises(ServiceError) as error:
        package_path(path)
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_archive_roundtrip_preserves_every_file_and_binary_byte():
    files = {"SKILL.md": b"Skill", "resources/file.bin": bytes(range(256))}
    assert read_archive(archive_files(files), InstallationSettings()) == files


def test_archive_does_not_extract_symbolic_links():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        entry = zipfile.ZipInfo("link")
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(entry, "../outside")
    with pytest.raises(ServiceError) as error:
        read_archive(buffer.getvalue(), InstallationSettings())
    assert error.value.code == ErrorCode.INVALID_REQUEST


@pytest.mark.parametrize("files", [{"A": b"1", "a": b"2"}, {"file": b"1", "file/child": b"2"}])
def test_archive_colliding_files_are_rejected(files):
    with pytest.raises(ServiceError) as error:
        read_archive(archive_files(files), InstallationSettings())
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_compressed_source_limits_apply_to_expanded_content():
    archive = archive_files({"large": b"0" * 1024})
    with pytest.raises(ServiceError) as error:
        read_archive(archive, InstallationSettings(max_file_bytes=512))
    assert error.value.code == ErrorCode.PAYLOAD_TOO_LARGE


def test_executable_mode_is_preserved_without_setuid_or_other_privileged_bits():
    files = {"bin/tool": b"#!/bin/sh\nexit 0\n", "README.md": b"Reference"}
    executable = set()
    assert (
        read_archive(
            archive_files(files, {"bin/tool"}), InstallationSettings(), executable_paths=executable
        )
        == files
    )
    assert executable == {"bin/tool"}


def test_case_variant_parent_directories_are_not_merged():
    with pytest.raises(ServiceError) as error:
        read_archive(archive_files({"A/one": b"1", "a/two": b"2"}), InstallationSettings())
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_local_capture_preserves_resources_and_omits_repository_management_data(tmp_path):
    (tmp_path / "SKILL.md").write_bytes(b"Skill")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_bytes(b"Private repository metadata")
    assert read_directory(tmp_path, InstallationSettings(), CaptureControl(10)) == {
        "SKILL.md": b"Skill"
    }
