"""Resolve current builtin SDKs into reviewable, fully hashed candidate locks."""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any


def requirements_packages(text: str) -> list[dict[str, Any]]:
    packages = []
    for line in text.replace("\\\n", " ").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;]+)", line)
        if match is None:
            continue
        hashes = sorted(set(re.findall(r"--hash=sha256:([a-f0-9]{64})", line)))
        if not hashes:
            raise ValueError("Every resolved package must have SHA-256 hashes.")
        packages.append(
            {
                "name": re.sub(r"[-_.]+", "-", match[1]).lower(),
                "version": match[2],
                "sha256": hashes,
            }
        )
    if not packages or len({item["name"] for item in packages}) != len(packages):
        raise ValueError("A resolved lock requires unique, hashed packages.")
    return sorted(packages, key=lambda item: item["name"])


def refresh(
    source: Path,
    audit: Path,
    destination: Path,
    uv: Path,
    workers: int,
    identifiers: list[str] | None = None,
) -> dict[str, Any]:
    spec = importlib.util.spec_from_file_location("reviewed_sdk_catalog", source / "sdk_catalog.py")
    assert spec is not None and spec.loader is not None
    catalog = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(catalog)
    metadata = json.loads(audit.read_text(encoding="utf-8"))
    destination.mkdir(parents=True, exist_ok=True)
    current = source / "providers/sdk-runtime-locks"
    results = {}
    environment = dict(os.environ)
    environment.update(PIP_CONFIG_FILE=os.devnull, UV_NO_PROGRESS="1")

    def resolve(identifier: str) -> dict[str, Any]:
        root = catalog.SDK_ADAPTERS[identifier][0]
        latest = metadata[root]["version"]
        original_path = next(current.glob(f"{identifier}-*.json"))
        original = json.loads(original_path.read_text())
        old = next(
            item["version"] for item in original["requirements"]["packages"] if item["name"] == root
        )
        inputs = [f"{root}=={latest}"]
        inputs.extend(
            f"{name}>={version}"
            for name, version in catalog.SDK_PINNED_DEPENDENCIES.get(identifier, {}).items()
        )
        path = destination / f"{identifier}.in"
        path.write_text("\n".join(inputs) + "\n", encoding="utf-8")
        compiled = destination / f"{identifier}.txt"
        command = [
            str(uv),
            "pip",
            "compile",
            str(path),
            "--output-file",
            str(compiled),
            "--generate-hashes",
            "--upgrade",
            "--python-version",
            "3.12",
            "--python",
            sys.executable,
            "--python-platform",
            "aarch64-apple-darwin" if original["system"] == "darwin" else "windows",
            "--index-url",
            "https://pypi.org/simple",
            "--cache-dir",
            str(source.parent / ".uv-cache"),
            "--no-header",
            "--no-annotate",
            "--only-binary",
            ":all:",
        ]
        for package in original.get("source_builds", []):
            command.extend(["--no-binary", package])
        log = destination / f"{identifier}.log"
        target_environment = {**environment}
        if original["system"] == "darwin":
            target_environment["MACOSX_DEPLOYMENT_TARGET"] = "26.0"
        with log.open("w", encoding="utf-8") as output:
            result = subprocess.run(
                command, stdout=output, stderr=output, env=target_environment, timeout=600
            )
        if result.returncode:
            return {"status": "blocked", "before": old, "latest": latest, "log": str(log)}
        original["requirements"]["packages"] = requirements_packages(compiled.read_text())
        target = destination / original_path.name
        target.write_text(json.dumps(original, indent=2) + "\n", encoding="utf-8")
        return {
            "status": "resolved",
            "before": old,
            "latest": latest,
            "packages": len(original["requirements"]["packages"]),
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = {
            pool.submit(resolve, identifier): identifier
            for identifier in (identifiers or catalog.SDK_ADAPTERS)
        }
        for task in as_completed(tasks):
            identifier = tasks[task]
            try:
                results[identifier] = task.result()
            except Exception as error:
                results[identifier] = {"status": "blocked", "error_type": type(error).__name__}
            (destination / "resolution-report.json").write_text(
                json.dumps(results, indent=2), encoding="utf-8"
            )
            print(
                identifier, results[identifier]["status"], len(results), "/", len(tasks), flush=True
            )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--uv", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--integration", action="append")
    options = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "resources"
    refresh(
        source, options.audit, options.destination, options.uv, options.workers, options.integration
    )


if __name__ == "__main__":
    main()
