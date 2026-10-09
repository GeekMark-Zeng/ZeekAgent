// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { useWorkspaceAvailability } from "../src/features/workspaces/use-workspace-availability";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
const rows = [
  { id: "old", name: "Test", root_path: "/projects/on-service-host" },
];

it("checks the service host and refreshes availability on focus", async () => {
  const context = clientContext();
  const read = vi
    .spyOn(context.api, "read")
    .mockResolvedValueOnce({ status: "missing" })
    .mockResolvedValueOnce({ status: "available" });
  const view = renderHook(() => useWorkspaceAvailability(rows), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("missing"),
  );
  expect(read).toHaveBeenCalledWith(
    "getWorkspaceAvailability",
    { path: { workspace_id: "old" } },
    true,
  );
  act(() => window.dispatchEvent(new Event("focus")));
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("available"),
  );
});

it("discards a previous connection's late directory check", async () => {
  let finish!: (value: unknown) => void;
  const context = clientContext();
  vi.spyOn(context.api, "read")
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValueOnce({ status: "available" });
  let endpoint = "http://127.0.0.1:1111";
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
  await act(async () => finish({ status: "missing" }));
  expect(view.result.current.availability.old).toBe("available");
});

it("reports unknown instead of deleted when a service check fails", async () => {
  const context = clientContext();
  vi.spyOn(context.api, "read")
    .mockResolvedValueOnce({ status: "missing" })
    .mockRejectedValueOnce(new Error("Disconnected"));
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
    expect(view.result.current.availability.old).toBe("unknown"),
  );
});
