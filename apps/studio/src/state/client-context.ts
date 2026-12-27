import { createContext, useContext } from "react";
import type { OperationId } from "../../../../packages/client-sdk/generated/operation-types";
import type { RequestOptions } from "../../../../packages/desktop-bridge/channel-client";
import type { CoreApi } from "../../../../packages/client-core/api";
import type { RecordValue } from "../../../../packages/client-core/records";
import type { ConnectionInfo, ConnectionMode } from "../../../../packages/client-sdk/protocol";
import type { ProfileAccess } from "./profile-access";
export type Page =
  | "sessions"
  | "hyperagent"
  | "workflows"
  | "agents"
  | "skills"
  | "mcp"
  | "plugins"
  | "memories"
  | "activity"
  | "settings";
export interface ActionDialog {
  operation: OperationId;
  presentation?: "confirmed-checkpoint" | {
    kind: "replay";
    preview: RecordValue;
    checkpoint?: RecordValue;
  };
  options?: RequestOptions;
  initial?: unknown;
  title?: string;
  onSuccess?: (data: RecordValue) => void;
  lockedFields?: string[];
  lockVersion?: boolean;
  fieldChoices?: Record<string, Array<string | null>>;
}
export type ConversationSource =
  | {
      kind: "message";
      id: string;
      version: number;
      digest: string;
      role?: "coordinator";
      runId?: string;
      generation?: number;
    }
  | ({ runId: string; generation: number } & (
      | { kind: "question" | "approval"; id: string; version: number }
      | { kind: "operation"; id: string; version: number; digest: string; databaseEpoch: string }
      | { kind: "checkpoint"; id: string }
      | { kind: "browser_execution"; id: string }
      | { kind: "browser_report"; id: string; reportId: string }
      | { kind: "delivery_file"; id: string; path: string; digest: string; revalidated: boolean }
    ));
export interface ObjectiveInputLocation {
  objectiveId: string;
  inputId: string;
  revision: number;
  databaseEpoch: string;
}
export interface ClientContext {
  api: CoreApi;
  page: Page;
  navigate: (page: Page, source?: ObjectiveInputLocation) => void;
  objectiveSource?: ObjectiveInputLocation;
  selectedSessionId: string;
  selectSession: (id: string, source?: ConversationSource) => void;
  conversationSource?: ConversationSource & { sessionId: string };
  workspaceId: string;
  selectWorkspace: (id: string) => void;
  draftKey: string;
  startSessionDraft: (workspaceId: string) => void;
  endpoint: string;
  serviceConnection: ConnectionInfo | null;
  profileAccess?: ProfileAccess;
  connected: boolean;
  connecting: boolean;
  connectionError: Error | null;
  connect: (endpoint?: string, mode?: ConnectionMode) => Promise<void>;
  dialog: ActionDialog | null;
  openAction: (dialog: ActionDialog) => void;
  closeDialog: () => void;
  notice: (message: string) => void;
  showConnection: boolean;
  setShowConnection: (value: boolean) => void;
}
export const Context = createContext<ClientContext | null>(null);
export function useClient() {
  const context = useContext(Context);
  if (!context) throw new Error("ClientProvider is required");
  return context;
}
