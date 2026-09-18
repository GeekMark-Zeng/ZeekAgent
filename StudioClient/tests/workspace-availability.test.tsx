// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import {
  inspectWorkspaceDirectories,
  type WorkspaceDirectoryResult,
} from "../src/bridge/workspace-directories";
import { useWorkspaceAvailability } from "../src/features/workspaces/use-workspace-availability";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../src/bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  desktopAvailable: () => true,
}));
vi.mock("../src/bridge/workspace-directories", () => ({
  inspectWorkspaceDirectories: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const rows = [{ id: "old", name: "Test", root_path: "C:/Projects/Test" }];
const result = (status: WorkspaceDirectoryResult["status"]) => [
  { workspace_id: "old", root_path: "C:/Projects/Test", status },
];

it("rechecks directory availability when returning to the app", async () => {
  vi.mocked(inspectWorkspaceDirectories)
    .mockResolvedValueOnce(result("missing"))
    .mockResolvedValueOnce(result("available"));
  const context = clientContext();
  const view = renderHook(() => useWorkspaceAvailability(rows), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("missing"),
  );
  act(() => window.dispatchEvent(new Event("focus")));
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("available"),
  );
});

it("discards an old connection's late directory check", async () => {
  let finish!: (value: WorkspaceDirectoryResult[]) => void;
  vi.mocked(inspectWorkspaceDirectories)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValueOnce(result("available"));
  let endpoint = "http://127.0.0.1:1111";
  const context = clientContext();
  const view = renderHook(() => useWorkspaceAvailability(rows), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={{ ...context, endpoint }}>
        {children}
      </ClientTestContext>
    ),
  });
  endpoint = "http://127.0.0.1:2222";
  view.rerender();
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("available"),
  );
  await act(async () => finish(result("missing")));
  expect(view.result.current.availability.old).toBe("available");
});

it("does not report a missing directory when the native check fails", async () => {
  vi.mocked(inspectWorkspaceDirectories)
    .mockResolvedValueOnce(result("missing"))
    .mockRejectedValueOnce(new Error("Disconnected"));
  const context = clientContext();
  const view = renderHook(() => useWorkspaceAvailability(rows), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("missing"),
  );
  act(() => view.result.current.refreshAvailability());
  await waitFor(() =>
    expect(view.result.current.availability.old).toBeUndefined(),
  );
});
