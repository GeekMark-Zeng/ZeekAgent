import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import type { ReactNode } from "react";
import { vi } from "vitest";
import { Context, type ClientContext } from "../../apps/studio/src/state/client-context";
import { CoreApi } from "../../packages/client-core/api";
export function clientContext(
  overrides: Partial<ClientContext> = {},
): ClientContext {
  return {
    api: new CoreApi((...args) => sendServiceRequest(...args)),
    page: "sessions",
    navigate: vi.fn(),
    selectedSessionId: "s1",
    selectSession: vi.fn(),
    workspaceId: "",
    selectWorkspace: vi.fn(),
    draftKey: "initial",
    startSessionDraft: vi.fn(),
    endpoint: "http://127.0.0.1:8765",
    serviceConnection: null,
    connected: true,
    connecting: false,
    connectionError: null,
    connect: vi.fn(async () => {}),
    dialog: null,
    openAction: vi.fn(),
    closeDialog: vi.fn(),
    notice: vi.fn(),
    showConnection: false,
    setShowConnection: vi.fn(),
    ...overrides,
  };
}
export function ClientTestContext({
  value,
  children,
}: {
  value: ClientContext;
  children: ReactNode;
}) {
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
