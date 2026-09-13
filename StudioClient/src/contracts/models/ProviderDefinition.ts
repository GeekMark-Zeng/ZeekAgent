// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ProviderDefinition = { "name": string; "protocol": "openai_chat" | "openai_responses" | "anthropic_messages" | "google_genai" | "ollama_chat"; "integration_id"?: (string | null); "sdk_runtime_ref"?: (string | null); "base_url": string; "credential_ref"?: (Schemas["Id"] | null); "model_profiles": Array<Schemas["ModelProfile"]>; "embedding_profile"?: (Schemas["EmbeddingProfile"] | null); "fallback_model_refs"?: Array<string> };
