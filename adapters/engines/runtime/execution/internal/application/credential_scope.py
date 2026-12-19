"""Prepare encrypted scope copies without changing or exposing the original credential."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any

from cryptography.fernet import Fernet
from pydantic import JsonValue

from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.credentials import Credential
from zeekagent.domain.serialization import canonical_json, sha256_hex, utc_now
from zeekagent.security.keyring import unavailable

if TYPE_CHECKING:
    from zeekagent.adapters.engines.runtime.execution.internal.application.credentials import (
        CredentialService,
    )


async def prepare_credential_copies(
    service: CredentialService,
    rows: dict[str, dict[str, Any]],
    references: list[str],
    target: WriteScope,
    source_workspace: str | None,
    operation_id: str,
) -> tuple[list[dict[str, JsonValue]], dict[str, str]]:
    copies: list[dict[str, JsonValue]] = []
    replacements = {}
    for reference in references:
        row = rows[reference]
        await service.require_reference(reference, kind=row["kind"], workspace_id=source_workspace)
        identifier = (
            "credential_" + sha256_hex({"operation": operation_id, "source": reference})[:32]
        )
        ciphertext = None
        if row["source"] == "system_keyring":
            secret = await service.resolve(
                reference, kind=row["kind"], workspace_id=source_workspace
            )
            master = await service.vault.read(row["key_id"])
            if master is None:
                raise unavailable()
            ciphertext = base64.b64encode(
                Fernet(master).encrypt(
                    canonical_json(
                        {
                            "schema_version": 1,
                            "credential_id": identifier,
                            "scope": target.scope,
                            "workspace_id": target.workspace_id,
                            "kind": row["kind"],
                            "secret": secret,
                        }
                    ).encode()
                )
            ).decode("ascii")
        now = utc_now()
        resource = Credential.model_validate(row["snapshot_json"]).model_copy(
            update={
                "id": identifier,
                "version": 1,
                "created_at": now,
                "updated_at": now,
                "status": "available"
                if row["source"] == "system_keyring"
                else row["snapshot_json"]["status"],
                "diagnostics": [],
            }
        )
        copies.append(
            {
                "source_id": reference,
                "source_version": row["version"],
                "scope": target.scope,
                "workspace_id": target.workspace_id,
                "key_id": row["key_id"],
                "env_var": row["env_var"],
                "ciphertext": ciphertext,
                "resource": resource.model_dump(mode="json"),
            }
        )
        replacements[reference] = identifier
    return copies, replacements
