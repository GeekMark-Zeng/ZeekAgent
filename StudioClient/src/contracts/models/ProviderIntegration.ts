// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ProviderIntegration = { "id": string; "name": string; "built_in"?: true; "kind": "native_sdk" | "protocol" | "alias"; "package": string; "import_path": string; "documentation_url": string; "implementation_status": "available" | "pending"; "supported_protocols": Array<"openai_chat" | "openai_responses" | "anthropic_messages" | "google_genai" | "ollama_chat">; "default_base_urls"?: { [key: string]: string }; "alias_of"?: (string | null); "constraints"?: Array<string> };
