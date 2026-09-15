"""Stable provider identities and purpose-bound activation fingerprints."""

from zeekagent.domain.providers import ProviderDefinition, ProviderFileEntry
from zeekagent.domain.serialization import content_digest, sha256_hex


def provider_id(entry: ProviderFileEntry, workspace_id: str | None) -> str:
    return (
        "provider_"
        + sha256_hex({"workspace_id": workspace_id, "identity": entry.id or entry.definition.name})[
            :32
        ]
    )


def activation_digest(definition: ProviderDefinition, workspace_id: str | None) -> str:
    embedding = definition.embedding_profile
    return content_digest(
        {
            "workspace_id": workspace_id,
            "protocol": definition.protocol,
            "base_url": definition.base_url,
            "credential_ref": definition.credential_ref,
            **(
                {"cloud_identity": definition.cloud_identity.model_dump(mode="json")}
                if definition.cloud_identity
                else {}
            ),
            **({"kalibr": definition.kalibr.model_dump(mode="json")} if definition.kalibr else {}),
            **(
                {"spendguard": definition.spendguard.model_dump(mode="json")}
                if definition.spendguard
                else {}
            ),
            **({"oci": definition.oci.model_dump(mode="json")} if definition.oci else {}),
            **(
                {"watsonx": definition.watsonx.model_dump(mode="json")}
                if definition.watsonx
                else {}
            ),
            **(
                {"bedrock": definition.bedrock.model_dump(mode="json")}
                if definition.bedrock
                else {}
            ),
            **({"vertex": definition.vertex.model_dump(mode="json")} if definition.vertex else {}),
            **({"abso": definition.abso.model_dump(mode="json")} if definition.abso else {}),
            **(
                {"azure_openai": definition.azure_openai.model_dump(mode="json")}
                if definition.azure_openai is not None
                else {}
            ),
            **(
                {"shroud": definition.shroud.model_dump(mode="json")}
                if definition.shroud is not None
                else {}
            ),
            **(
                {"cloudflare": definition.cloudflare.model_dump(mode="json")}
                if definition.cloudflare is not None
                else {}
            ),
            "embedding_base_url": embedding.base_url if embedding else None,
            "embedding_credential_ref": embedding.credential_ref if embedding else None,
            **(
                {"integration_id": definition.integration_id}
                if definition.integration_id is not None
                else {}
            ),
            **(
                {"sdk_runtime_ref": definition.sdk_runtime_ref}
                if definition.sdk_runtime_ref is not None
                else {}
            ),
        }
    )
