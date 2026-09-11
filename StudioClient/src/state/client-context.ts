import { createContext, useContext } from "react";
import type { OperationId } from "../contracts/operation-types";
import type { RequestOptions } from "../bridge/channel-client";
import type { CoreApi } from "./api";
import type { RecordValue } from "./records";
export type Page =
  | "sessions"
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
  options?: RequestOptions;
  initial?: unknown;
  title?: string;
  onSuccess?: (data: RecordValue) => void;
  lockedFields?: string[];
  lockVersion?: boolean;
  fieldChoices?: Record<string, Array<string | null>>;
}
export interface ClientContext {
  api: CoreApi;
  page: Page;
  navigate: (page: Page) => void;
  selectedSessionId: string;
  selectSession: (id: string) => void;
  workspaceId: string;
  selectWorkspace: (id: string) => void;
  endpoint: string;
  connected: boolean;
  connecting: boolean;
  connectionError: Error | null;
  connect: (endpoint?: string) => Promise<void>;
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
