// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { useWorkspaceAvailability } from "../../apps/studio/src/features/workspaces/use-workspace-availability";
import { ClientTestContext, clientContext } from "./client-test-context";
import { request } from "../../packages/desktop-bridge/channel-client";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));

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

it("shares a simultaneous directory inspection between visible workspace controls", async () => {
  const context = clientContext();
  let finish!: () => void;
  const probe = vi.mocked(request).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = () =>
          resolve({ status: 200, headers: {}, data: { status: "available" } });
      }),
  );
  const view = renderHook(
    () => [useWorkspaceAvailability(rows), useWorkspaceAvailability(rows)],
    {
      wrapper: ({ children }: { children: ReactNode }) => (
        <ClientTestContext value={context}>{children}</ClientTestContext>
      ),
    },
  );
  await act(async () => finish());
  await waitFor(() =>
    expect(view.result.current.map((item) => item.availability.old)).toEqual([
      "available",
      "available",
    ]),
  );
  expect(probe).toHaveBeenCalledTimes(1);
});

it("rechecks an identical directory after reconnecting on the same endpoint", async () => {
  const context = clientContext();
  let finish!: (value: unknown) => void;
  vi.spyOn(context.api, "read")
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValueOnce({ status: "available" });
  const view = renderHook(() => useWorkspaceAvailability(rows), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  act(() => context.api.clear());
  view.rerender();
  await act(async () => finish({ status: "missing" }));
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("available"),
  );
});

it("rechecks a reassociated workspace before showing a response for its old root", async () => {
  const context = clientContext();
  let finish!: () => void;
  const response = (version: number, status: string) => ({
    status: 200,
    headers: {},
    data: { workspace_id: "old", workspace_version: version, status },
  });
  const probe = vi
    .mocked(request)
    .mockReset()
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve(response(1, "missing"));
        }),
    )
    .mockResolvedValue(response(2, "available"));
  const view = renderHook(
    ({ version }) => useWorkspaceAvailability([{ ...rows[0], version }]),
    {
      initialProps: { version: 1 },
      wrapper: ({ children }: { children: ReactNode }) => (
        <ClientTestContext value={context}>{children}</ClientTestContext>
      ),
    },
  );
  view.rerender({ version: 2 });
  await act(async () => finish());
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("available"),
  );
  expect(probe).toHaveBeenCalledTimes(2);
});

it("reports unknown when both checks refer to an older workspace revision", async () => {
  const context = clientContext();
  const probe = vi
    .mocked(request)
    .mockReset()
    .mockResolvedValue({
      status: 200,
      headers: {},
      data: { workspace_version: 2, status: "missing" },
    });
  const view = renderHook(
    () => useWorkspaceAvailability([{ ...rows[0], version: 3 }]),
    {
      wrapper: ({ children }: { children: ReactNode }) => (
        <ClientTestContext value={context}>{children}</ClientTestContext>
      ),
    },
  );
  await waitFor(() =>
    expect(view.result.current.availability.old).toBe("unknown"),
  );
  expect(probe).toHaveBeenCalledTimes(2);
});
