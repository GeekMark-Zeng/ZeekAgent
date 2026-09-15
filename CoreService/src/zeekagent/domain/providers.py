"""Provider definitions and explicitly declared model capabilities."""

import re
from datetime import date
from typing import Annotated, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, StrictBool, field_validator, model_validator

from zeekagent.domain.cloud_identity import CloudIdentityOptions, secret_identity
from zeekagent.domain.configuration import ResourceSource, WriteScope
from zeekagent.domain.model_wrappers import KalibrOptions, SpendGuardOptions
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.oci import OCIOptions
from zeekagent.domain.provider_integrations import (
    IntegrationId,
    ProviderProtocol,
    SDKRuntimeRef,
    validate_integration_protocol,
)
from zeekagent.domain.resources import (
    NonemptyString,
    Page,
    PatchModel,
    Resource,
    _nonnullable_schema,
)

ModelSource = Literal["turn", "session", "agent", "workspace", "service"]
ReasoningEffort = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]


def http_api_url(value: str) -> str:
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError as exc:
        raise ValueError("Invalid provider HTTP endpoint.") from exc
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or any(character.isspace() for character in value)
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("Use an HTTP endpoint without credentials, query, or fragment.")
    return value.rstrip("/")


class ModelProfile(StrictModel):
    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [{"required": ["context_window_tokens"]}, {"required": ["max_input_tokens"]}]
        }
    )
    name: NonemptyString
    context_window_tokens: PositiveInt | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        json_schema_extra=_nonnullable_schema,
        description="Shared input/output window; reserves max_output_tokens before input checks.",
    )
    max_input_tokens: PositiveInt | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        json_schema_extra=_nonnullable_schema,
        description="Legacy input-only allowance, mutually exclusive with context_window_tokens.",
    )
    max_output_tokens: PositiveInt
    vision: StrictBool = Field(
        description="User-declared image input capability; overrides static integration metadata."
    )
    tool_calling: StrictBool
    structured_output: StrictBool
    reasoning: StrictBool = False
    reasoning_effort: ReasoningEffort | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Requested effort for this model; omission uses the provider default.",
    )
    reasoning_effort_levels: list[ReasoningEffort] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        json_schema_extra={"uniqueItems": True},
        description="User-declared supported levels. Empty means unknown, not unsupported.",
    )
    image_media_types: list[str] = Field(default_factory=list)
    capability_source: Literal["declared", "discovered", "tested"] = "declared"

    @model_validator(mode="after")
    def effort_matches_declared_capability(self) -> Self:
        if len(set(self.reasoning_effort_levels)) != len(self.reasoning_effort_levels):
            raise ValueError("Reasoning effort levels must be unique.")
        if (
            self.reasoning_effort is not None or self.reasoning_effort_levels
        ) and not self.reasoning:
            raise ValueError("Reasoning settings require the model's reasoning capability.")
        if (
            self.reasoning_effort is not None
            and self.reasoning_effort_levels
            and self.reasoning_effort not in self.reasoning_effort_levels
        ):
            raise ValueError("The requested effort is absent from the model's declared levels.")
        return self

    @field_validator("context_window_tokens", "max_input_tokens", mode="before")
    @classmethod
    def explicit_capacity_is_not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("An explicit model capacity cannot be null.")
        return value

    @model_validator(mode="after")
    def capacity_leaves_room_for_input(self) -> Self:
        if (self.context_window_tokens is None) == (self.max_input_tokens is None):
            raise ValueError(
                "Specify exactly one of context_window_tokens and legacy max_input_tokens."
            )
        if (
            self.context_window_tokens is not None
            and self.context_window_tokens <= self.max_output_tokens
        ):
            raise ValueError(
                "The context window must exceed max_output_tokens to leave room for input."
            )
        return self

    @property
    def input_token_limit(self) -> int:
        if self.context_window_tokens is not None:
            return self.context_window_tokens - self.max_output_tokens
        assert self.max_input_tokens is not None
        return self.max_input_tokens


class EmbeddingProfile(StrictModel):
    base_url: str = Field(json_schema_extra={"format": "uri"})
    model: NonemptyString
    dimensions: PositiveInt
    request_dimensions: PositiveInt | None = Field(
        default=None,
        description="Optional API dimensions parameter; when set, must equal dimensions.",
    )
    credential_ref: NonemptyString | None = None

    _validate_url = field_validator("base_url")(http_api_url)

    @model_validator(mode="after")
    def requested_dimensions_match_output(self) -> Self:
        if self.request_dimensions is not None and self.request_dimensions != self.dimensions:
            raise ValueError("Requested embedding dimensions must match the expected vector width.")
        return self


class AzureOpenAIOptions(StrictModel):
    api_version: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}(?:-preview)?$")]

    @field_validator("api_version")
    @classmethod
    def valid_version_date(cls, value: str) -> str:
        date.fromisoformat(value[:10])
        return value


class ShroudOptions(StrictModel):
    agent_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$")]
    upstream_provider: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]


class CloudflareOptions(StrictModel):
    account_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class AbsoOptions(StrictModel):
    fast_model: NonemptyString
    slow_model: NonemptyString


class VertexOptions(StrictModel):
    project: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
    location: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
    api_version: Literal["v1", "v1beta1"] = "v1"


class BedrockOptions(StrictModel):
    region: Annotated[str, Field(pattern=r"^[a-z]{2}(?:-[a-z0-9]+)+-\d+$")]
    base_model_id: NonemptyString | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Optional known foundation model for opaque inference profile IDs; "
            "no lookup is performed."
        ),
    )


class WatsonxOptions(StrictModel):
    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [
                {
                    "required": ["project_id"],
                    "properties": {"project_id": {"type": "string"}, "space_id": {"type": "null"}},
                },
                {
                    "required": ["space_id"],
                    "properties": {"space_id": {"type": "string"}, "project_id": {"type": "null"}},
                },
            ]
        }
    )
    api_version: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    project_id: NonemptyString | None = Field(default=None, exclude_if=lambda value: value is None)
    space_id: NonemptyString | None = Field(default=None, exclude_if=lambda value: value is None)
    mode: Literal["foundation", "deployment"] = "foundation"
    auth_mode: Literal["iam_api_key", "bearer"] = "iam_api_key"
    iam_url: str = "https://iam.cloud.ibm.com/identity/token"
    _validate_iam_url = field_validator("iam_url")(http_api_url)

    @model_validator(mode="after")
    def valid_target(self) -> Self:
        date.fromisoformat(self.api_version)
        if (self.project_id is None) == (self.space_id is None):
            raise ValueError("Select exactly one Watsonx project or space.")
        return self


class ProviderDefinition(StrictModel):
    model_config = ConfigDict(
        json_schema_extra={
            "allOf": [
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "chatkalibr"}},
                    },
                    "then": {
                        "required": ["kalibr", "sdk_runtime_ref"],
                        "properties": {
                            "kalibr": {"type": "object"},
                            "sdk_runtime_ref": {"type": "string"},
                            "protocol": {"const": "kalibr_router"},
                        },
                    },
                    "else": {"properties": {"kalibr": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "spendguardchatmodel"}},
                    },
                    "then": {
                        "required": ["spendguard", "sdk_runtime_ref"],
                        "properties": {
                            "spendguard": {"type": "object"},
                            "sdk_runtime_ref": {"type": "string"},
                            "protocol": {"const": "spendguard"},
                            "base_url": {"const": "local://spendguard"},
                            "credential_ref": {"type": "null"},
                        },
                    },
                    "else": {
                        "properties": {
                            "spendguard": {"type": "null"},
                            "base_url": {"not": {"const": "local://spendguard"}},
                        }
                    },
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "chatapplefoundationmodels"}},
                    },
                    "then": {
                        "required": ["sdk_runtime_ref"],
                        "properties": {
                            "sdk_runtime_ref": {"type": "string"},
                            "protocol": {"const": "apple_foundation"},
                            "base_url": {"const": "local://apple-foundation-models"},
                            "credential_ref": {"type": "null"},
                            "model_profiles": {
                                "items": {"properties": {"name": {"const": "system"}}}
                            },
                        },
                    },
                    "else": {
                        "properties": {
                            "base_url": {"not": {"const": "local://apple-foundation-models"}}
                        }
                    },
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {
                            "integration_id": {
                                "enum": ["chatocigenerativeai", "chatocimodeldeployment"]
                            }
                        },
                    },
                    "then": {
                        "required": ["oci", "sdk_runtime_ref"],
                        "properties": {
                            "oci": {"type": "object"},
                            "sdk_runtime_ref": {"type": "string"},
                            "protocol": {"enum": ["oci_chat", "oci_deployment"]},
                        },
                    },
                    "else": {"properties": {"oci": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "chatwatsonx"}},
                    },
                    "then": {
                        "required": ["watsonx", "sdk_runtime_ref"],
                        "properties": {
                            "watsonx": {"type": "object"},
                            "protocol": {"const": "watsonx_chat"},
                            "sdk_runtime_ref": {"type": "string"},
                        },
                    },
                    "else": {"properties": {"watsonx": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "chatbedrock"}},
                    },
                    "then": {
                        "required": ["bedrock", "sdk_runtime_ref"],
                        "properties": {
                            "bedrock": {"type": "object"},
                            "protocol": {"const": "bedrock_converse"},
                            "sdk_runtime_ref": {"type": "string"},
                        },
                    },
                    "else": {"properties": {"bedrock": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {
                            "integration_id": {"enum": ["chatvertexai", "chatanthropicvertex"]}
                        },
                    },
                    "then": {
                        "required": ["vertex", "sdk_runtime_ref"],
                        "properties": {
                            "vertex": {"type": "object"},
                            "sdk_runtime_ref": {"type": "string"},
                            "model_profiles": {
                                "items": {
                                    "properties": {
                                        "name": {"pattern": r"^[A-Za-z0-9][A-Za-z0-9._@:-]{0,255}$"}
                                    }
                                }
                            },
                        },
                    },
                    "else": {"properties": {"vertex": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "chatrunpod"}},
                    },
                    "then": {
                        "properties": {
                            "model_profiles": {
                                "items": {
                                    "properties": {"name": {"pattern": r"^[A-Za-z0-9_-]{1,200}$"}}
                                }
                            }
                        }
                    },
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "chatabso"}},
                    },
                    "then": {
                        "required": ["abso", "sdk_runtime_ref"],
                        "properties": {
                            "abso": {"type": "object"},
                            "sdk_runtime_ref": {"type": "string"},
                            "protocol": {"const": "openai_chat"},
                        },
                    },
                    "else": {"properties": {"abso": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "azurechatopenai"}},
                    },
                    "then": {
                        "required": ["azure_openai"],
                        "properties": {
                            "azure_openai": {"type": "object"},
                            "protocol": {"const": "openai_chat"},
                            "sdk_runtime_ref": {"type": "null"},
                        },
                    },
                    "else": {"properties": {"azure_openai": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "1claw"}},
                    },
                    "then": {
                        "required": ["shroud"],
                        "properties": {
                            "shroud": {"type": "object"},
                            "protocol": {"const": "openai_chat"},
                            "sdk_runtime_ref": {"type": "null"},
                        },
                    },
                    "else": {"properties": {"shroud": {"type": "null"}}},
                },
                {
                    "if": {
                        "required": ["integration_id"],
                        "properties": {"integration_id": {"const": "chatcloudflareworkersai"}},
                    },
                    "then": {
                        "required": ["cloudflare", "sdk_runtime_ref"],
                        "properties": {
                            "cloudflare": {"type": "object"},
                            "sdk_runtime_ref": {"type": "string"},
                            "protocol": {"const": "openai_chat"},
                        },
                    },
                    "else": {"properties": {"cloudflare": {"type": "null"}}},
                },
            ]
        }
    )
    name: NonemptyString
    protocol: ProviderProtocol
    integration_id: IntegrationId | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Optional builtin selection; omission keeps the custom protocol configuration.",
    )
    sdk_runtime_ref: SDKRuntimeRef | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Immutable installed SDK environment reference for worker integrations.",
    )
    base_url: str = Field(json_schema_extra={"format": "uri"})
    azure_openai: AzureOpenAIOptions | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Required only for AzureChatOpenAI. Model profile names identify deployments.",
    )
    shroud: ShroudOptions | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Required only for 1Claw; credential_ref identifies its agent API key.",
    )
    cloudflare: CloudflareOptions | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Required only for Cloudflare Workers AI; identifies the account route.",
    )
    credential_ref: NonemptyString | None = None
    watsonx: WatsonxOptions | None = Field(default=None, exclude_if=lambda value: value is None)
    oci: OCIOptions | None = Field(default=None, exclude_if=lambda value: value is None)
    cloud_identity: CloudIdentityOptions | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    kalibr: KalibrOptions | None = Field(default=None, exclude_if=lambda value: value is None)
    spendguard: SpendGuardOptions | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    bedrock: BedrockOptions | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Required only for ChatBedrock; selects the explicit AWS region.",
    )
    vertex: VertexOptions | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Required only for Vertex; freezes project, region, and API version.",
    )
    abso: AbsoOptions | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Required only for ChatAbso; selects both upstream routing candidates.",
    )
    model_profiles: list[ModelProfile]
    embedding_profile: EmbeddingProfile | None = None
    fallback_model_refs: list[str] = Field(default_factory=list)

    _validate_url = field_validator("base_url")(
        lambda value: (
            value
            if value in {"local://apple-foundation-models", "local://spendguard"}
            else http_api_url(value)
        )
    )

    @model_validator(mode="after")
    def model_names_are_unique(self) -> Self:
        validate_integration_protocol(self.integration_id, self.protocol, self.sdk_runtime_ref)
        if self.cloud_identity is not None:
            mode = self.cloud_identity.mode
            allowed_ids = {
                "azure": {"azurechatopenai", "azureaichatcompletionsmodel"},
                "google": {"chatvertexai", "chatanthropicvertex"},
                "aws": {"chatbedrock"},
                "databricks": {"chatdatabricks"},
            }[mode.split("_", 1)[0]]
            if self.integration_id not in allowed_ids:
                raise ValueError("Cloud identity mode does not match this provider.")
            if self.cloud_identity.sdk_runtime_ref is None and self.sdk_runtime_ref is None:
                raise ValueError("Cloud identity requires an installed authentication SDK runtime.")
            if secret_identity(mode) != (self.credential_ref is not None):
                raise ValueError(
                    "Select a credential reference only for a secret-based cloud identity."
                )
        if (self.integration_id == "chatkalibr") != (self.kalibr is not None):
            raise ValueError("Kalibr options are required only for ChatKalibr.")
        if (self.integration_id == "spendguardchatmodel") != (self.spendguard is not None):
            raise ValueError("SpendGuard options are required only for SpendGuardChatModel.")
        if self.spendguard is not None:
            if self.base_url != "local://spendguard" or self.credential_ref is not None:
                raise ValueError(
                    "SpendGuard uses its explicit local socket without API key credentials."
                )
        elif self.base_url == "local://spendguard":
            raise ValueError("The SpendGuard URI is only valid for SpendGuardChatModel.")
        if self.integration_id == "chatapplefoundationmodels":
            if (
                self.base_url != "local://apple-foundation-models"
                or self.credential_ref is not None
            ):
                raise ValueError("Apple uses the local framework URI without credentials.")
            if any(p.name != "system" for p in self.model_profiles):
                raise ValueError("Apple exposes the single system model.")
        elif self.base_url == "local://apple-foundation-models":
            raise ValueError("The local framework URI is only valid for Apple.")
        if (self.integration_id in {"chatocigenerativeai", "chatocimodeldeployment"}) != (
            self.oci is not None
        ):
            raise ValueError("OCI options are required only for OCI integrations.")
        if (
            self.oci is not None
            and self.oci.auth_mode == "profile"
            and self.credential_ref is not None
        ):
            raise ValueError("OCI profile authentication cannot also select an API key reference.")
        if (self.integration_id == "chatabso") != (self.abso is not None):
            raise ValueError("Abso routing options are required only for ChatAbso.")
        if (self.integration_id == "azurechatopenai") != (self.azure_openai is not None):
            raise ValueError("Azure options are required only for AzureChatOpenAI.")
        if (self.integration_id == "1claw") != (self.shroud is not None):
            raise ValueError("Shroud options are required only for 1Claw.")
        if (self.integration_id == "chatcloudflareworkersai") != (self.cloudflare is not None):
            raise ValueError("Cloudflare account options are required only for Workers AI.")
        names = [profile.name for profile in self.model_profiles]
        if (self.integration_id == "chatwatsonx") != (self.watsonx is not None):
            raise ValueError("Watsonx options are required only for ChatWatsonx.")
        if (
            self.watsonx is not None
            and self.watsonx.mode == "deployment"
            and any(
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", name) or name in {".", ".."}
                for name in names
            )
        ):
            raise ValueError("Watsonx deployment names must be literal path segments.")
        if (self.integration_id == "chatbedrock") != (self.bedrock is not None):
            raise ValueError("Bedrock region options are required only for ChatBedrock.")
        if self.bedrock is not None and any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:/._-]{0,2047}", name)
            or any(segment in {".", ".."} for segment in name.split("/"))
            for name in names
        ):
            raise ValueError("Bedrock model identifiers must be literal IDs or ARNs.")
        if (self.integration_id in {"chatvertexai", "chatanthropicvertex"}) != (
            self.vertex is not None
        ):
            raise ValueError("Vertex options are required only for Vertex native integrations.")
        if self.vertex is not None and any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._@:-]{0,255}", name) for name in names
        ):
            raise ValueError("Vertex model names must identify literal publisher model IDs.")
        if self.integration_id == "chatrunpod" and any(
            not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", name) for name in names
        ):
            raise ValueError("RunPod model names must identify literal endpoint IDs.")
        if self.azure_openai is not None and any(
            name in {".", ".."} or re.search(r"[\s/\\?#%\x00-\x1f]", name) for name in names
        ):
            raise ValueError("Azure deployment names must be literal, nonempty URL path segments.")
        if len(names) != len(set(names)):
            raise ValueError("Model names must be unique within a provider.")
        return self


class ProviderCreate(StrictModel):
    definition: ProviderDefinition
    write_scope: WriteScope
    enabled: StrictBool = False


class ProviderPatch(PatchModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()
    definition: ProviderDefinition | None = None
    enabled: StrictBool | None = None


class ProviderTest(StrictModel):
    model_config = ConfigDict(
        json_schema_extra={
            "not": {
                "required": ["test_kind", "model_ref"],
                "properties": {"test_kind": {"const": "embedding"}},
            }
        }
    )
    model_ref: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    test_kind: Literal["chat", "embedding"] = "chat"

    @model_validator(mode="before")
    @classmethod
    def explicit_model_is_not_null(cls, value: object) -> object:
        if isinstance(value, dict) and "model_ref" in value and value["model_ref"] is None:
            raise ValueError("An explicit probe model cannot be null.")
        if (
            isinstance(value, dict)
            and value.get("test_kind") == "embedding"
            and "model_ref" in value
        ):
            raise ValueError("Embedding probes use embedding_profile and cannot specify model_ref.")
        return value


class Provider(Resource):
    definition: ProviderDefinition
    source: ResourceSource
    enabled: StrictBool
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class ProviderPage(Page[Provider]):
    pass


class DiscoveredModel(StrictModel):
    kind: Literal["discovered"]
    name: NonemptyString
    display_name: str | None = None
    max_input_tokens: PositiveInt | None = None
    max_output_tokens: PositiveInt | None = None
    vision: StrictBool | None = None
    tool_calling: StrictBool | None = None
    structured_output: StrictBool | None = None
    reasoning: StrictBool | None = None
    image_media_types: list[str] | None = None
    capability_source: Literal["discovered"] = "discovered"
    source: Literal["provider"] = "provider"


class ModelDiscover(StrictModel):
    pass


class ModelPage(Page[ModelProfile | DiscoveredModel]):
    pass


class ProviderFileEntry(StrictModel):
    id: NonemptyString | None = None
    enabled: StrictBool = False
    definition: ProviderDefinition


class ModelBinding(StrictModel):
    model_ref: NonemptyString
    selection_source: ModelSource
    provider: ProviderDefinition
    profile: ModelProfile
    provider_scope: Literal["user", "workspace"]
    workspace_id: str | None = None
    provider_resource_id: NonemptyString | None = None
    dependencies: dict[str, "ModelBinding"] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
