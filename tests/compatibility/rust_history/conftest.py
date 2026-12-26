"""Keep cutover reservations on private copies of the selected programs."""

import os
import shutil

import pytest

from tests.compatibility import native_service


@pytest.fixture(scope="session")
def handoff_programs(tmp_path_factory):
    source = native_service.BIN
    destination = tmp_path_factory.mktemp("handoff-programs")
    if native_service.PACKAGED:
        # The same complete inventory is sealed and used for startup. The
        # release directory must not acquire any synthetic observation holds.
        return shutil.copytree(source, destination / "core-runtime")
    # Cargo can hard-link a debug executable to its entry under deps/. The
    # offline verifier deliberately rejects an executable with two paths.
    for program in ("zeekagent-server", "zeekagent-migrate"):
        shutil.copy2(source / (program + native_service.SUFFIX), destination)
    return destination


@pytest.fixture(autouse=True)
def isolated_handoff(request, monkeypatch):
    if os.getenv("ZEEK_NATIVE_HTTP") == "1":
        monkeypatch.setattr(native_service, "BIN", request.getfixturevalue("handoff_programs"))
