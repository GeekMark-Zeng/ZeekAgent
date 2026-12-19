// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SubagentMessageEventPayload = ({ "kind": "message"; "action": "message_queued" | "message_delivered"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "message_id": (Schemas["Id"] | null); "message_cursor": number });
