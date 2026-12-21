"""Strict legacy rows, immutable blob references, and observable directory identity."""

import base64
import hashlib
import os
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO

from zeekagent.adapters.storage.internal.persistence.database_schema import metadata
from zeekagent.adapters.storage.internal.persistence.restore_guard import checked_file
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.mcp import ENV_REFERENCE
from zeekagent.domain.serialization import canonical_json, content_digest

from .checkpoint_values import MAX_PAYLOAD, read_json
from .profile_source import directory, ensure_capacity

# These indexes and cursor caches are regenerated, never imported as executable SQL.
_DERIVED = {
    "sqlite_sequence",
    "checkpoints",
    "writes",
    "store_migrations",
    "zeek_checkpoint_parts",
    "zeek_checkpoint_payloads",
    "zeek_checkpoint_chunks",
    "zeek_message_search",
    "zeek_memory_search",
    "zeek_list_snapshot_items",
    "zeek_list_snapshots",
    "zeek_page_cursors",
    "zeek_hyper_item_totals",
}
_DERIVED.update(
    f"zeek_{index}_search_{suffix}"
    for index in ("memory", "message")
    for suffix in ("config", "data", "idx", "content", "docsize")
)


def allowed_tables(db: sqlite3.Connection) -> list[str]:
    present = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if set(metadata.tables) - present or present - set(metadata.tables) - _DERIVED - {"store"}:
        raise ValueError("The legacy database contains missing or unrecognized business tables")
    if (
        "zeek_hyper_item_totals" in present
        and db.execute(
            "WITH counts AS (SELECT objective_id,count(*) AS total"
            " FROM zeek_hyper_work_items GROUP BY objective_id)"
            " SELECT 1 FROM counts a FULL JOIN zeek_hyper_item_totals b"
            " ON a.objective_id=b.objective_id"
            " WHERE a.total IS NOT b.total LIMIT 1"
        ).fetchone()
    ):
        raise ValueError("Workspace assignment totals do not match the work item ledger")
    for name, table in metadata.tables.items():
        columns = {r[1] for r in db.execute(f'PRAGMA table_info("{name}")')}
        if not {c.name for c in table.columns}.issubset(columns):
            raise ValueError(f"The legacy table {name} is incomplete")
    return sorted(present - _DERIVED)


def identity(row: sqlite3.Row) -> dict[str, object]:
    name = row["id"]
    result: dict[str, object] = {
        "workspace_id": name,
        "canonical_root": row["canonical_root"],
        "status": "unavailable",
    }
    if row["deleted_at"] is not None:
        return {**result, "status": "deleted"}
    saved = read_json(row["root_identity"])
    try:
        root = directory(Path(row["canonical_root"]))
        first = root.stat()
        if {"device": first.st_dev, "inode": first.st_ino} != saved:
            return {**result, "status": "changed"}
        if os.name == "nt":
            import win32con
            import win32file

            flags = win32con.FILE_FLAG_BACKUP_SEMANTICS | win32file.FILE_FLAG_OPEN_REPARSE_POINT
            handle = win32file.CreateFile(
                str(root), 0, 3, None, win32con.OPEN_EXISTING, flags, None
            )
            try:
                fields = win32file.GetFileInformationByHandle(handle)
                device = fields[4] & 0xFFFFFFFF
                inode = ((fields[8] & 0xFFFFFFFF) << 32) | (fields[9] & 0xFFFFFFFF)
                if (
                    fields[0] & win32con.FILE_ATTRIBUTE_REPARSE_POINT
                    or not os.path.samestat(first, root.stat())
                    or device != first.st_dev & 0xFFFFFFFF
                    or inode != first.st_ino
                ):
                    return {**result, "status": "changed"}
            finally:
                handle.Close()
        else:
            device, inode = first.st_dev, first.st_ino
        return {**result, "status": "available", "device": device, "inode": inode}
    except (OSError, ValueError):
        return result


def _secure_settings(value: Any, depth: int = 0) -> None:
    if depth > 64:
        raise ValueError("Configuration is too deeply nested")
    if isinstance(value, dict):
        for name, item in value.items():
            if not isinstance(name, str):
                raise ValueError("Invalid configuration key")
            key = name.casefold().replace("-", "_")
            if (
                key == "env"
                and isinstance(item, dict)
                and any(
                    not isinstance(v, str) or not ENV_REFERENCE.fullmatch(v) for v in item.values()
                )
            ):
                raise ValueError("Move inline secrets to protected references before migration")
            if (
                key
                in {
                    "api_key",
                    "apikey",
                    "access_token",
                    "refresh_token",
                    "client_secret",
                    "authorization",
                    "proxy_authorization",
                    "password",
                    "private_key",
                    "x_api_key",
                    "cookie",
                    "x_auth_token",
                    "x_access_token",
                    "secret_access_key",
                }
                and item
            ):
                reference = (
                    re.sub(r"^(?:Bearer|Basic|Token)[ \t]+", "", item, flags=re.I)
                    if isinstance(item, str)
                    else ""
                )
                if not ENV_REFERENCE.fullmatch(reference):
                    raise ValueError("Move inline secrets to protected references before migration")
            _secure_settings(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _secure_settings(item, depth + 1)


def _verify(name: str, row: sqlite3.Row) -> None:
    if (
        name == "zeek_messages"
        and content_digest(read_json(row["content_json"])) != row["content_digest"]
    ):
        raise ValueError("Message content failed digest verification")
    if name == "zeek_message_versions":
        saved = read_json(row["snapshot_json"])
        if (
            saved.get("id") != row["message_id"]
            or saved.get("version") != row["version"]
            or content_digest(saved["content_blocks"]) != saved.get("content_digest")
        ):
            raise ValueError("Message version failed identity verification")
    if (
        name == "zeek_config_snapshots"
        and content_digest(read_json(row["snapshot_json"])) != row["digest"]
    ):
        raise ValueError("Legacy configuration failed digest verification")
    if name in {
        "zeek_providers",
        "zeek_provider_versions",
        "zeek_credentials",
        "zeek_settings_views",
        "zeek_configuration_mutations",
        "zeek_mcp_connections",
    }:
        for key in row.keys():
            if key.endswith("_json") and row[key] is not None:
                _secure_settings(read_json(row[key]))
    if name == "zeek_configuration_mutations":
        if row["state"] not in ("completed", "conflict") or row["pending_path"] is not None:
            raise ValueError("An incomplete legacy configuration update requires reconciliation")
        raw = row["content"]
        if not isinstance(raw, bytes):
            raise ValueError("Invalid configuration receipt content")
        digest = "missing" if row["delete_target"] else "sha256:" + hashlib.sha256(raw).hexdigest()
        if digest != row["target_digest"] or (row["delete_target"] and raw):
            raise ValueError("A completed configuration mutation has inconsistent content")


def _encode(name: str, row: sqlite3.Row) -> str:
    values = dict(row)
    for key, value in values.items():
        if isinstance(value, bytes):
            if (name, key) == ("zeek_configuration_mutations", "content"):
                # The applied file is transferred separately. Retired mutation
                # bytes are never executable or a second source of credentials.
                values[key] = {"$digest": values["target_digest"], "byte_length": len(value)}
                continue
            if (name, key) == ("store", "value"):
                read_json(value.decode("utf-8"))
            elif (name, key) != ("zeek_credentials", "ciphertext"):
                raise ValueError(f"Unrecognized binary data in {name}")
            values[key] = {"$bytes": base64.b64encode(value).decode("ascii")}
    return canonical_json(values)


def stream(db: sqlite3.Connection, output: BinaryIO) -> dict[str, Any]:
    counts: dict[str, int] = {}
    identities = []
    signing_keys = 0
    checksum = hashlib.sha256()
    for name in allowed_tables(db):
        counts[name] = 0
        # Only the names from the pinned schema can reach this SELECT.
        for row in db.execute(f'SELECT * FROM "{name}" ORDER BY rowid'):
            if name == "zeek_service_meta" and row["key"] == "event_signing_key":
                signing_keys += 1
                continue
            _verify(name, row)
            if name == "zeek_workspaces":
                identities.append(identity(row))
            text = _encode(name, row)
            counts[name] += 1
            record = {
                "table": name,
                "ordinal": counts[name],
                "entity_json": text,
                "digest": hashlib.sha256(text.encode()).hexdigest(),
            }
            line = (canonical_json(record) + "\n").encode()
            if len(line) > MAX_PAYLOAD or output.write(line) != len(line):
                raise ValueError(f"Entity transfer failed in {name}")
            checksum.update(line)
    return {
        "counts": counts,
        "sha256": checksum.hexdigest(),
        "identities": identities,
        "retired_event_keys": signing_keys,
    }


def _references(db: sqlite3.Connection, assets: Path) -> Iterator[SnapshotBlob]:
    for (raw,) in db.execute("SELECT snapshot_json FROM zeek_artifacts"):
        saved = Artifact.model_validate_json(raw)
        if saved.status == "ready":
            yield SnapshotBlob(digest=saved.digest, byte_length=saved.byte_length)
        elif saved.status != "unavailable":
            raise ValueError("A preparing artifact requires reconciliation")
    manifests: set[str] = set()
    for (raw,) in db.execute("SELECT snapshot_json FROM zeek_snapshots"):
        manifest = SnapshotBlob.model_validate(read_json(raw)["manifest"])
        yield manifest
        if manifest.digest in manifests:
            continue
        path = checked_file(assets / "blobs" / manifest.digest[7:])
        if path.stat().st_size > MAX_PAYLOAD:
            raise ValueError("The file manifest exceeds the supported size")
        data = path.read_bytes()
        files = FileManifest.model_validate_json(data)
        if (
            files.canonical_bytes() != data
            or "sha256:" + hashlib.sha256(data).hexdigest() != manifest.digest
        ):
            raise ValueError("The snapshot manifest is not canonical")
        manifests.add(manifest.digest)
        for file in files.files:
            yield SnapshotBlob(digest=file.digest, byte_length=file.byte_length)


def _config_files(assets: Path) -> Iterator[Path]:
    for name in (
        "config.yaml",
        "mcp.json",
        "agents",
        "skills",
        "mcp",
        "commands",
        "home/.agents/skills",
        "workflows",
        "plugins",
    ):
        path = assets / name
        if not os.path.lexists(path):
            continue
        if name in ("config.yaml", "mcp.json"):
            checked_file(path)
            yield path
        else:
            for item in directory(path).rglob("*"):
                checked_file(item, directory=item.is_dir())
                if not item.is_dir():
                    yield item


def _config_digest(path: Path) -> str:
    import yaml

    suffix = path.suffix.lower()
    if suffix in {".json", ".yaml", ".yml"}:
        with path.open("rb") as stream:
            data = stream.read(4 * 1024 * 1024 + 1)
        if len(data) > 4 * 1024 * 1024:
            raise ValueError("Configuration size is outside the supported limit")
        raw = data.decode("utf-8-sig")
        _secure_settings(read_json(raw) if suffix == ".json" else yaml.safe_load(raw))
        return hashlib.sha256(data).hexdigest()
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files(db: sqlite3.Connection, assets: Path, output: Path) -> dict[str, dict[str, object]]:
    objects = output / "objects"
    objects.mkdir()
    entries: dict[str, dict[str, object]] = {}

    def add(source: Path, size: int, digest: str, name: str) -> None:
        target = objects / digest
        if target.exists():
            if target.stat().st_size != size:
                raise ValueError("Inconsistent duplicate object size")
        else:
            checked_file(source)
            if source.stat().st_size != size:
                raise ValueError("Object size changed during export")
            ensure_capacity(output, size)
            with source.open("rb") as src, target.open("xb") as out:
                hasher = hashlib.sha256()
                while data := src.read(1024 * 1024):
                    hasher.update(data)
                    out.write(data)
                out.flush()
                os.fsync(out.fileno())
            if hasher.hexdigest() != digest or target.stat().st_size != size:
                raise ValueError("Object digest changed during export")
        entries[name] = {"size": size, "sha256": digest}

    # Keep checking every logical reference, but open each content-addressed
    # object only once. A previously verified object never authorizes another size.
    for item in _references(db, assets):
        digest = item.digest[7:]
        name = "blobs/" + digest
        if name in entries:
            if entries[name]["size"] != item.byte_length:
                raise ValueError("Inconsistent duplicate object size")
            continue
        add(assets / "blobs" / digest, item.byte_length, digest, name)
    for path in _config_files(assets):
        checked_file(path)
        size = path.stat().st_size
        if size > MAX_PAYLOAD:
            raise ValueError("Configuration file is too large")
        digest = _config_digest(path)
        name = path.relative_to(assets).as_posix()
        add(path, size, digest, name)
    return entries
