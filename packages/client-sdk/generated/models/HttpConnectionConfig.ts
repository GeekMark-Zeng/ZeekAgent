// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HttpConnectionConfig = { "transport": "streamable_http" | "sse"; "url": string; "headers"?: { [key: string]: string }; "auth": Schemas["McpAuthConfig"] };
