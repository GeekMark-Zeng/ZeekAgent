"""Use the Docker SDK against one explicit local engine, with no host environment forwarding."""

import hashlib
import importlib
import io
import json
import os
import tarfile
from pathlib import Path
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.sandbox import SandboxSettings


def service_label(data_dir: Path) -> str:
    return hashlib.sha256(str(data_dir.resolve()).encode()).hexdigest()[:24]


def engine_endpoint(settings: SandboxSettings) -> str:
    return settings.endpoint or (
        "npipe:////./pipe/docker_engine" if os.name == "nt" else "unix:///var/run/docker.sock"
    )


def connect_engine(settings: SandboxSettings) -> Any:
    try:
        docker = importlib.import_module("docker")
    except ImportError:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Install the sandbox extra and run a local Docker-compatible Linux engine.",
            503,
        ) from None
    client = None
    try:
        client = docker.DockerClient(base_url=engine_endpoint(settings), timeout=5, version="auto")
        if client.info().get("OSType") != "linux":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The sandbox requires a Linux container engine.",
                503,
            )
        return client
    except ServiceError:
        if client is not None:
            client.close()
        raise
    except Exception:
        if client is not None:
            client.close()
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The configured local container engine is unavailable.",
            503,
        ) from None


def container_options(
    settings: SandboxSettings,
    root: Path,
    cwd: Path,
    argv: list[str],
    name: str,
    owner: str,
    operation_id: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    if not settings.enabled or settings.image is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Enable sandbox execution with an installed immutable image ID.",
            503,
        )
    relative = cwd.relative_to(root).as_posix()
    request = {
        "uid": settings.uid,
        "gid": settings.gid,
        "argv": argv,
        "cwd": "/workspace" if relative == "." else "/workspace/" + relative,
        "timeout_seconds": timeout_seconds,
        "lease_seconds": settings.lease_seconds,
    }
    guard = Path(__file__).with_name("container_guard.py").read_text(encoding="utf-8")
    return {
        "image": settings.image,
        "name": name,
        "entrypoint": ["/usr/local/bin/python", "-I", "-S", "-u", "-c", guard],
        "command": [json.dumps(request, ensure_ascii=True)],
        "working_dir": "/",
        "user": "0:0",
        "read_only": True,
        "cap_drop": ["ALL"],
        "cap_add": ["SETUID", "SETGID", "KILL"],
        "security_opt": ["no-new-privileges:true"],
        "network_mode": "none",
        "ipc_mode": "private",
        "cgroupns": "private",
        "privileged": False,
        "mem_limit": settings.memory_bytes,
        "memswap_limit": settings.memory_bytes,
        "nano_cpus": int(settings.cpus * 1_000_000_000),
        "pids_limit": settings.pids_limit,
        "volumes": {str(root): {"bind": "/workspace", "mode": "rw"}},
        "tmpfs": {
            "/tmp": f"rw,nosuid,nodev,size={settings.tmpfs_bytes},mode=1777",
            "/run/zeek": "rw,nosuid,nodev,noexec,size=1048576,mode=0700",
        },
        "labels": {"zeek.owner": owner, "zeek.operation": operation_id, "zeek.environment": name},
        "restart_policy": {"Name": "no"},
        "use_config_proxy": False,
        "stdin_open": False,
        "tty": False,
        "healthcheck": {"test": ["NONE"]},
    }


def verify_container(container: Any, owner: str, operation_id: str, name: str) -> None:
    container.reload()
    labels = container.attrs.get("Config", {}).get("Labels", {})
    if any(
        labels.get(key) != value
        for key, value in {
            "zeek.owner": owner,
            "zeek.operation": operation_id,
            "zeek.environment": name,
        }.items()
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The container ownership does not match.", 403
        )


def probe_image(settings: SandboxSettings) -> None:
    if not settings.enabled or settings.image is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Enable sandbox execution with an installed immutable image ID.",
            503,
        )
    client = connect_engine(settings)
    try:
        image = client.images.get(settings.image)
        if image.id != settings.image or image.attrs.get("Os") != "linux":
            raise ValueError("The configured image is not the expected Linux image.")
    except Exception:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Install the configured Linux image before isolated execution.",
            503,
        ) from None
    finally:
        client.close()


def guard_result(container: Any) -> tuple[int, str] | None:
    try:
        chunks, metadata = container.get_archive("/run/zeek/result.json", chunk_size=4096)
    except Exception as error:
        if getattr(error, "status_code", None) == 404:
            return None
        raise
    if not 0 < metadata.get("size", 0) <= 4096:
        raise ValueError("The container result metadata exceeds its limit.")
    data = bytearray()
    try:
        for chunk in chunks:
            data.extend(chunk)
            if len(data) > 65536:
                raise ValueError("The container result archive exceeds its limit.")
    finally:
        if hasattr(chunks, "close"):
            chunks.close()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        members = archive.getmembers()
        if (
            len(members) != 1
            or members[0].name != "result.json"
            or not members[0].isfile()
            or members[0].size > 4096
        ):
            raise ValueError("The private container result archive is invalid.")
        source = archive.extractfile(members[0])
        assert source is not None
        result = json.loads(source.read(4097))
    if (
        not isinstance(result, dict)
        or type(result.get("exit_code")) is not int
        or result.get("reason") not in ("completed", "timeout", "error")
    ):
        raise ValueError("The private container result is invalid.")
    return result["exit_code"], result["reason"]
