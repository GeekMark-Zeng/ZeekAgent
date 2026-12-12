// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperNotificationPage = { "items": Array<Schemas["HyperNotification"]>; "unread_count": number; "event_position"?: (Schemas["EventPosition"] | null); "reminder_count"?: (number | null); "next_cursor"?: (string | null) };
