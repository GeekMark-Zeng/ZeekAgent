"""Build a deduplicated offline SDK bundle from reviewed release locks."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

from packaging.tags import sys_tags
from packaging.utils import canonicalize_name, parse_wheel_filename

from zeekagent.adapters.filesystem.api.package_installation import (
    require_plain_ancestors,
)
from zeekagent.adapters.models.api.sdk_environments import SDKRuntimePlan


def prepare(destination: Path, cache: Path) -> None:
    require_plain_ancestors(destination)
    require_plain_ancestors(cache)
    destination.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    wheels = destination / "wheels"
    wheels.mkdir(exist_ok=True)
    catalog = files("zeekagent.resources").joinpath("providers/bundled-provider-sdks.json")
    tags = set(sys_tags())
    cached: dict[tuple[str, str], list[tuple[Path, str]]] = {}

    def index_cache() -> None:
        cached.clear()
        for wheel in cache.glob("*.whl"):
            require_plain_ancestors(wheel)
            name, version, _, supported = parse_wheel_filename(wheel.name)
            if not tags.intersection(supported):
                continue
            with wheel.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            cached.setdefault((str(name), str(version)), []).append((wheel, digest))

    index_cache()
    references = {}
    for identifier in json.loads(catalog.read_text(encoding="utf-8")):
        source = files("zeekagent.resources").joinpath(
            f"providers/sdk-runtime-locks/{identifier}-win32-amd64.json"
        )
        plan = SDKRuntimePlan.model_validate_json(source.read_bytes())
        if plan.source_builds or plan.system != sys.platform:
            raise ValueError("The desktop bundle requires native-platform wheels.")

        def available(package):
            return next(
                (
                    path
                    for path, digest in cached.get(
                        (canonicalize_name(package.name), package.version), []
                    )
                    if digest in package.sha256
                ),
                None,
            )

        missing = [
            package for package in plan.requirements.packages if not available(package)
        ]
        if missing:
            lock = cache / "download.lock"
            lock.write_text(
                "\n".join(
                    f"{package.name}=={package.version} "
                    + " ".join("--hash=sha256:" + digest for digest in package.sha256)
                    for package in missing
                )
                + "\n",
                encoding="utf-8",
            )
            try:
                subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-m",
                        "pip",
                        "download",
                        "--isolated",
                        "--disable-pip-version-check",
                        "--no-input",
                        "--no-deps",
                        "--only-binary=:all:",
                        "--require-hashes",
                        "--timeout",
                        "20",
                        "--retries",
                        "2",
                        "--index-url",
                        "https://pypi.org/simple",
                        "--dest",
                        str(cache),
                        "-r",
                        str(lock),
                    ],
                    check=True,
                    env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            finally:
                lock.unlink(missing_ok=True)
            index_cache()
        for package in plan.requirements.packages:
            wheel = available(package)
            if wheel is None:
                raise ValueError(
                    f"Missing verified wheel: {package.name}=={package.version}"
                )
            target = wheels / wheel.name
            if not target.exists():
                shutil.copyfile(wheel, target)
        references[identifier] = plan.reference
        print(
            f"Bundled SDK: {identifier} ({len(plan.requirements.packages)} locked packages)",
            flush=True,
        )
    (destination / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "plans": references}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"Provider bundle: {len(references)} integrations, {len(list(wheels.iterdir()))} wheels",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    prepare(args.destination.resolve(), args.cache.resolve())
