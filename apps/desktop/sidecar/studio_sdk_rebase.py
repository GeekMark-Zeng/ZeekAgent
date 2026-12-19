"""Rebind desktop-owned SDK environments when the bundled Python moves."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from filelock import FileLock
from zeekagent.adapters.filesystem.api.package_installation import require_plain_ancestors
from zeekagent.adapters.models.api.sdk_environments import SDKEnvironments, SDKRuntimePlan


def replace_config(path: Path, content: bytes) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".desktop-python-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def desktop_home(path: Path) -> bool:
    return path.name.lower() == "core-runtime" and path.parent.name.lower() in {
        "debug", "release", "resources", "desktop-resources",
    }


def rebase_desktop_sdks(data_dir: Path) -> int:
    environments = SDKEnvironments(data_dir)
    if not environments.root.exists():
        return 0
    require_plain_ancestors(environments.root)
    current = Path(sys.base_prefix).resolve()
    if current.name != "core-runtime" or not (current / "studio-runtime.json").is_file():
        raise ValueError("SDK rebasing requires the verified desktop runtime.")
    repaired = 0
    # Use the existing service ownership lock. Never mutate a running service's SDKs.
    with FileLock(str(data_dir / "service.lock"), timeout=0, thread_local=False):
        for directory in sorted(environments.root.iterdir()):
            manifest = directory / "manifest.json"
            if not directory.is_dir() or not manifest.is_file():
                continue
            require_plain_ancestors(manifest)
            if manifest.stat().st_size > 1024 * 1024:
                raise ValueError("SDK manifest exceeds its limit.")
            plan = SDKRuntimePlan.model_validate_json(manifest.read_bytes())
            if directory != environments.directory(plan.reference):
                raise ValueError("SDK installation identity does not match its directory.")
            with FileLock(str(environments.root / (plan.reference + ".lock")), timeout=5):
                executable = environments.resolve(plan.reference, plan.integration_id)
                config = directory / "environment/pyvenv.cfg"
                require_plain_ancestors(config)
                if config.stat().st_nlink != 1:
                    raise ValueError("SDK configuration cannot be linked to another file.")
                if config.stat().st_size > 8192:
                    raise ValueError("SDK Python configuration exceeds its limit.")
                original = config.read_bytes()
                lines = original.decode("utf-8").splitlines()
                values = dict(line.split("=", 1) for line in lines if "=" in line)
                values = {key.strip(): value.strip() for key, value in values.items()}
                previous = Path(values.get("home", "")).resolve()
                version = values.get("version", "")
                current_version = sys.version.split()[0]
                if not desktop_home(previous) or (previous == current and version == current_version):
                    continue
                # Reuse locked CPython wheels only on the same ABI, never on a downgrade.
                if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
                    raise ValueError("Invalid SDK Python version.")
                release = tuple(map(int, version.split(".")))
                if release[:2] != sys.version_info[:2] or release[2] > sys.version_info.micro:
                    raise ValueError("SDK Python version changed. Reinstall its locked environment explicitly.")
                require_plain_ancestors(executable)
                changes = {"home": str(current), "version": current_version, "executable": str(current / "python.exe"),
                           "command": f'{current / "python.exe"} -m venv --without-pip {config.parent}'}
                updated = []
                for line in lines:
                    key = line.split("=", 1)[0].strip()
                    updated.append(f"{key} = {changes[key]}" if key in changes else line)
                replace_config(config, ("\n".join(updated) + "\n").encode("utf-8"))
                try:
                    probe = (
                        "import json,sys; "
                        "print(json.dumps([sys.base_prefix, sys.version.split()[0], sys.implementation.cache_tag]))"
                    )
                    result = subprocess.run(
                        [str(executable), "-I", "-S", "-c", probe],
                        capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    expected = [str(current), current_version, sys.implementation.cache_tag]
                    if result.returncode or json.loads(result.stdout) != expected:
                        raise ValueError("The relocated SDK interpreter did not validate.")
                except Exception:
                    replace_config(config, original)
                    raise
                repaired += 1
    return repaired
