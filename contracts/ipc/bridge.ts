import type {
  BridgeEvent,
  ConnectionMode,
  ErrorDetail,
  ServiceRequest,
} from "../../packages/client-sdk/protocol";
export interface RuntimeRequest {
  integration_id: string;
  action: "inspect" | "install" | "upgrade";
  proxy_env?: string | null;
}
export interface Subscription {
  subscription_id: string;
  session_id?: string;
  run_id?: string;
  workspace_id?: string;
  after?: string;
  exclude_deltas?: boolean;
}
import type { DesktopMenus } from "./menus";
import type { BrowserDisplay, BrowserState } from "./browser";
import type {
  BrowserTabId,
  BrowserTabRequest,
  BrowserTabsState,
} from "./tab-contract";
export const desktopProtocolVersion = 1;
export type TerminalEvent = Extract<
  BridgeEvent,
  { type: "response" | "connection" | "selection" | "file_saved" | "error" }
>;
export type Progress = (
  event: Extract<BridgeEvent, { type: "transfer_progress" }>,
) => void;
export interface Diagnostic {
  source: "window" | "promise" | "react";
  category: string;
  stack: string;
}
export interface DesktopWindow {
  minimize(): Promise<void>;
  toggleMaximize(): Promise<void>;
  close(): Promise<void>;
  isMaximized(): Promise<boolean>;
  onResized(callback: () => void): Promise<() => void>;
}
export interface DesktopBridge {
  reviewFactoryReset?(language: "en" | "zh-CN"): Promise<void>;
  readonly browsing?: {
    request(request: BrowserTabRequest): Promise<BrowserTabsState>;
    onChanged(callback: (state: BrowserTabsState) => void): () => void;
    onOpened(callback: (id: BrowserTabId) => void): () => void;
  };
  readonly browser?: {
    zoomFactor(): number;
    state(): Promise<BrowserState>;
    display(request: BrowserDisplay): Promise<void>;
    inspect(
      request: { sessionId: string; executionId: string },
      finish?: boolean,
    ): Promise<void>;
    onChanged(callback: (state: BrowserState) => void): () => void;
  };
  readonly menus?: DesktopMenus;
  readonly version: number;
  handshake(): Promise<{
    version: number;
    capabilities?: string[];
    state?: { entries: Record<string, string>; identity: string };
  }>;
  serviceRequest(request: ServiceRequest): Promise<TerminalEvent>;
  configure(
    id: string,
    endpoint?: string | null,
    mode?: ConnectionMode | null,
  ): Promise<TerminalEvent>;
  providerRuntime(id: string, request: RuntimeRequest): Promise<TerminalEvent>;
  chooseDirectory(id: string): Promise<TerminalEvent>;
  uploadFile(
    id: string,
    purpose: string,
    sessionId: string | null,
    onProgress?: Progress,
  ): Promise<TerminalEvent>;
  downloadFile(
    id: string,
    artifactId: string,
    filename: string,
    onProgress?: Progress,
  ): Promise<TerminalEvent>;
  saveVerificationMarkdown(id: string, markdown: string, revision: number): Promise<TerminalEvent>;
  openExternal(id: string, url: string): Promise<TerminalEvent>;
  listSystemFonts(id: string): Promise<TerminalEvent>;
  cancel(id: string): Promise<void>;
  subscribe(
    input: Subscription,
    callback: (event: BridgeEvent) => void,
  ): () => void;
  diagnostic(report: Diagnostic): Promise<void>;
  readonly window: DesktopWindow;
}
export interface IpcCall {
  version: number;
  id: string;
  method: string;
  args: Record<string, unknown>;
}
export type IpcResult =
  { ok: true; value: unknown } | { ok: false; error: ErrorDetail };

declare global {
  interface Window {
    zeekDesktop?: DesktopBridge;
  }
}
