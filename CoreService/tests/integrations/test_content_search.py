"""Native ripgrep, literal fallback, and bounded file selection behavior."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.internal.integrations import ripgrep as ripgrep
from zeekagent.modules.capabilities.files.internal.integrations.content_search import ContentSearch
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.ripgrep import (
    RipgrepBinary,
    resolve_ripgrep,
    search_batch,
)
from zeekagent.modules.capabilities.files.internal.persistence.workspace_git import CaptureControl
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    guard_interpreter,
)


@pytest.fixture(params=["native", "fallback"])
def backend(request):
    if request.param == "fallback":
        return None
    path = shutil.which("rg")
    if path is None:
        pytest.skip("Native ripgrep is not installed on this host.")
    return RipgrepBinary(Path(path), "path")


def search(root, backend, **args):
    return ContentSearch(ReadOnlyFiles(root)).execute(
        ContentSearchInput(**args), CaptureControl(10), backend
    )


def test_search_honors_nested_ignores_and_reports_unicode_lines(tmp_path, backend):
    (tmp_path / "src").mkdir()
    (tmp_path / ".gitignore").write_text("*.log\n")
    (tmp_path / "src/.gitignore").write_text("!keep.log\n")
    (tmp_path / "src/keep.log").write_bytes("first\n\u4e2d\u6587 target\r\n".encode())
    (tmp_path / "drop.log").write_text("target")
    (tmp_path / ".git").write_text("target")
    result = search(tmp_path, backend, pattern="target")
    assert result["matches"] == [
        {
            "path": "src/keep.log",
            "line_number": 2,
            "text": "\u4e2d\u6587 target",
            "line_truncated": False,
        }
    ]
    assert result["truncated"] is False
    assert bool(result["diagnostics"]) == (backend is None)


def test_search_scope_and_global_result_limit_are_explicit(tmp_path, backend):
    (tmp_path / "src").mkdir()
    (tmp_path / "a").write_text("target outside")
    (tmp_path / "src/b").write_text("target one\ntarget two\n")
    result = search(tmp_path, backend, pattern="target", path="src", limit=1)
    assert result["matches"] == [
        {"path": "src/b", "line_number": 1, "text": "target one", "line_truncated": False}
    ]
    assert result["truncated"] is True


def test_search_has_no_phantom_truncation_at_exact_limit(tmp_path, backend):
    (tmp_path / "a").write_text("target\n")
    result = search(tmp_path, backend, pattern="target", limit=1)
    assert len(result["matches"]) == 1
    assert result["truncated"] is False


def test_search_handles_a_carriage_return_before_crlf(tmp_path, backend):
    (tmp_path / "a").write_bytes(b"target\r\r\n")
    result = search(tmp_path, backend, pattern="target")
    assert result["matches"][0]["text"] == "target\r"


def test_native_regex_and_case_insensitive_modes(tmp_path):
    binary = resolve_ripgrep(CaptureControl(5))
    if binary is None:
        pytest.skip("Native ripgrep is unavailable.")
    (tmp_path / "a").write_text("FOO42\nbar\n")
    result = search(tmp_path, binary, pattern=r"foo\d+", regex=True, case_sensitive=False)
    assert result["matches"][0]["text"] == "FOO42"


@pytest.mark.parametrize("options", [{"regex": True}, {"case_sensitive": False}])
def test_fallback_refuses_modes_it_cannot_implement(tmp_path, options):
    with pytest.raises(ServiceError) as error:
        search(tmp_path, None, pattern="foo", **options)
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


def test_search_rejects_outside_scope(tmp_path, backend):
    with pytest.raises(ServiceError) as error:
        search(tmp_path, backend, pattern="foo", path="../outside")
    assert error.value.code == ErrorCode.PERMISSION_DENIED


def test_native_environment_config_cannot_enable_external_preprocessors(tmp_path, monkeypatch):
    binary = resolve_ripgrep(CaptureControl(5))
    if binary is None:
        pytest.skip("Native ripgrep is unavailable.")
    (tmp_path / "a").write_text("target")
    config = tmp_path / "rg-config"
    config.write_text("--invalid-option\n")
    monkeypatch.setenv("RIPGREP_CONFIG_PATH", str(config))
    assert search(tmp_path, binary, pattern="target")["matches"][0]["path"] == "a"


def test_bad_native_regex_is_reported_even_with_no_candidate_files(tmp_path):
    binary = resolve_ripgrep(CaptureControl(5))
    if binary is None:
        pytest.skip("Native ripgrep is unavailable.")
    with pytest.raises(ServiceError) as error:
        search(tmp_path, binary, pattern="(", regex=True)
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_unsupported_lookaround_returns_a_specific_literal_search_alternative(tmp_path):
    binary = resolve_ripgrep(CaptureControl(5))
    if binary is None:
        pytest.skip("Native ripgrep is unavailable.")
    source = tmp_path / "app.js"
    source.write_text("state.elapsed = 0;\n")
    with pytest.raises(ServiceError) as error:
        search(tmp_path, binary, pattern=r"state\.elapsed(?!Base|Now)", regex=True)
    assert error.value.code == ErrorCode.INVALID_REQUEST
    assert "look-around" in error.value.message
    assert "regex=false" in error.value.message
    assert source.read_text() == "state.elapsed = 0;\n"


def test_zero_literal_matches_explain_regex_metacharacters_without_changing_search(
    tmp_path, backend
):
    (tmp_path / "styles.css").write_text(".is-rescued { opacity: 0; }\n")
    result = search(tmp_path, backend, pattern="is-rescued|is-live")
    assert result["matches"] == []
    assert result["search_mode"] == "literal"
    assert any("regex=true" in item for item in result["diagnostics"])


def test_vendor_digest_is_checked_before_path_fallback(tmp_path, monkeypatch):
    directory = tmp_path / ripgrep.platform_key()
    directory.mkdir()
    binary = directory / ("rg.exe" if os.name == "nt" else "rg")
    binary.write_bytes(b"verified bytes")
    (directory / "manifest.json").write_text(
        json.dumps(
            {
                "version": ripgrep.VENDOR_VERSION,
                "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            }
        )
    )
    selected = resolve_ripgrep(CaptureControl(5), tmp_path)
    assert selected.source == "vendor" and selected.path == binary
    binary.write_bytes(b"modified")
    with pytest.raises(ServiceError) as error:
        resolve_ripgrep(CaptureControl(5), tmp_path)
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


def test_deadline_kills_and_waits_for_the_owned_search_process(tmp_path, monkeypatch):
    original = ripgrep.subprocess.Popen
    processes = []

    def spawn(args, **kwargs):
        process = original([guard_interpreter(), "-c", "import time; time.sleep(60)"], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(ripgrep.subprocess, "Popen", spawn)
    with pytest.raises(TimeoutError):
        search_batch(
            RipgrepBinary(Path(sys.executable), "path"),
            tmp_path,
            [],
            "a",
            regex=False,
            case_sensitive=True,
            limit=2,
            max_file_bytes=1024,
            control=CaptureControl(0.2),
        )
    assert len(processes) == 1
    assert processes[0].poll() is not None


def test_fixed_pattern_is_not_interpreted_as_a_cli_option(tmp_path, backend):
    (tmp_path / "--file").write_text("--help")
    assert search(tmp_path, backend, pattern="--help")["matches"][0]["path"] == "--file"


def test_preview_and_file_size_limits_are_reported(tmp_path, backend):
    (tmp_path / "large").write_bytes(b"x" * 2048)
    (tmp_path / "small").write_text("target" + "a" * 600)
    result = ContentSearch(ReadOnlyFiles(tmp_path, max_file_bytes=1024)).execute(
        ContentSearchInput(pattern="target"), CaptureControl(5), backend
    )
    assert result["skipped_large_files"] == 1
    assert result["matches"][0]["line_truncated"] is True
    assert len(result["matches"][0]["text"]) == 512


def test_fallback_excludes_binary_text_explicitly(tmp_path):
    (tmp_path / "a").write_bytes(b"target\x00")
    result = search(tmp_path, None, pattern="target")
    assert result["matches"] == []
    assert result["skipped_non_text_matches"] == 1


def test_malformed_json_is_not_a_successful_search(tmp_path, monkeypatch):
    original = ripgrep.subprocess.Popen
    processes = []

    def spawn(args, **kwargs):
        process = original([sys.executable, "-c", "print('not-json')"], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(ripgrep.subprocess, "Popen", spawn)
    with pytest.raises(ServiceError) as error:
        search_batch(
            RipgrepBinary(Path(sys.executable), "path"),
            tmp_path,
            [],
            "a",
            regex=False,
            case_sensitive=True,
            limit=2,
            max_file_bytes=1024,
            control=CaptureControl(5),
        )
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert processes[0].poll() is not None


def test_missing_path_binary_does_not_execute_a_workspace_shadow(tmp_path, monkeypatch):
    candidate = tmp_path / ("rg.exe" if os.name == "nt" else "rg")
    candidate.write_bytes(b"untrusted workspace file")
    candidate.chmod(0o755)
    directory = tmp_path / "empty-path"
    directory.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(directory))
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    assert resolve_ripgrep(CaptureControl(5), tmp_path / "vendor") is None
