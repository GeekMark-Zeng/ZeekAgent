// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { useTraceContexts } from "../../apps/studio/src/features/conversation/use-trace-contexts";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

function response(data: unknown) {
  return { status: 200, headers: {}, data };
}
function setup() {
  const client = clientContext();
  const view = renderHook(({ session }) => useTraceContexts(session), {
    initialProps: { session: "first" },
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={client}>{children}</ClientTestContext>
    ),
  });
  return { client, ...view };
}

it("does not load hidden trace history and releases it when the panel is hidden", async () => {
  bridge.request.mockImplementation(async (_, options) =>
    response({
      items:
        options.query.after_version === 0
          ? [{ id: "a", session_id: "first", version: 1 }]
          : [],
      next_version: 1,
      has_more: false,
    }),
  );
  const client = clientContext();
  const { result, rerender } = renderHook(
    ({ visible }) => useTraceContexts("first", visible),
    {
      initialProps: { visible: false },
      wrapper: ({ children }: { children: ReactNode }) => (
        <ClientTestContext value={client}>{children}</ClientTestContext>
      ),
    },
  );
  expect(bridge.request).not.toHaveBeenCalled();
  rerender({ visible: true });
  await waitFor(() => expect(result.current.rows).toHaveLength(1));
  rerender({ visible: false });
  expect(result.current.rows).toEqual([]);
  const calls = bridge.request.mock.calls.length;
  act(() => client.api.refresh("listSessionContexts"));
  expect(bridge.request).toHaveBeenCalledTimes(calls);
});

it("loads history pages incrementally and merges later revisions of the same context", async () => {
  let updated = false;
  bridge.request.mockImplementation(async (_, options) => {
    const cursor = options.query.after_version;
    const context = { id: "a", session_id: "first", version: 1 };
    return response({
      items:
        cursor === 0
          ? [context]
          : cursor === 1
            ? [{ id: "b", session_id: "first", version: 2 }]
            : cursor === 2 && updated
              ? [{ ...context, version: 3, usage: { input_tokens: 42 } }]
              : [],
      next_version: cursor < 2 ? cursor + 1 : updated ? 3 : 2,
      has_more: cursor === 0,
    });
  });
  const { client, result } = setup();
  await waitFor(() => expect(result.current.rows).toHaveLength(2));
  updated = true;
  act(() => client.api.refresh("listSessionContexts"));
  await waitFor(() =>
    expect(result.current.rows[0]).toMatchObject({
      version: 3,
      usage: { input_tokens: 42 },
    }),
  );
  expect(result.current.rows.map((row) => row.id)).toEqual(["a", "b"]);
  expect(
    bridge.request.mock.calls.filter(
      ([, opts]) => opts.query.after_version === 0,
    ),
  ).toHaveLength(1);
});

it("releases obsolete context pages after merging and on unmount", async () => {
  bridge.request.mockImplementation(async (_, options) =>
    response({
      items:
        options.query.after_version < 20
          ? [
              {
                id: "a",
                session_id: "first",
                version: options.query.after_version + 1,
              },
            ]
          : [],
      next_version: Math.min(20, options.query.after_version + 1),
      has_more: options.query.after_version < 19,
    }),
  );
  const { client, result, unmount } = setup();
  await waitFor(() => expect(result.current.rows[0]?.version).toBe(20));
  for (let version = 0; version < 20; version++)
    expect(
      client.api.snapshot(
        client.api.key("listSessionContexts", {
          path: { session_id: "first" },
          query: { after_version: version },
        }),
      ).data,
    ).toBeUndefined();
  unmount();
  expect(
    client.api.snapshot(
      client.api.key("listSessionContexts", {
        path: { session_id: "first" },
        query: { after_version: 20 },
      }),
    ).data,
  ).toBeUndefined();
});

it("does not apply a late context history response after changing sessions", async () => {
  let resolveFirst: (value: unknown) => void = () => {};
  bridge.request.mockImplementation(async (_, options) => {
    if (options.path.session_id === "first") {
      return new Promise((resolve) => {
        resolveFirst = resolve;
      });
    }
    return response({
      items:
        options.query.after_version === 0
          ? [{ id: "second-context", session_id: "second", version: 1 }]
          : [],
      next_version: 1,
      has_more: false,
    });
  });
  const { result, rerender } = setup();
  rerender({ session: "second" });
  await waitFor(() => expect(result.current.rows).toHaveLength(1));
  await act(async () =>
    resolveFirst(
      response({
        items: [{ id: "stale-context", session_id: "first", version: 9 }],
        next_version: 9,
        has_more: false,
      }),
    ),
  );
  expect(result.current.rows.map((row) => row.id)).toEqual(["second-context"]);
});

it("keeps loaded trace contexts while a refresh fails and allows retry", async () => {
  let failed = true;
  bridge.request.mockImplementation(async (_, options) => {
    if (options.query.after_version === 1 && failed)
      throw new Error("Disconnected");
    return response({
      items:
        options.query.after_version === 0
          ? [{ id: "a", session_id: "first", version: 1 }]
          : [],
      next_version: 1,
      has_more: false,
    });
  });
  const { result } = setup();
  await waitFor(() =>
    expect(result.current.error?.message).toBe("Disconnected"),
  );
  expect(result.current.rows.map((row) => row.id)).toEqual(["a"]);
  await act(async () => {
    await expect(result.current.retry()).resolves.toBeUndefined();
  });
  expect(result.current.error?.message).toBe("Disconnected");
  failed = false;
  await act(async () => {
    await result.current.retry();
  });
  expect(result.current.error).toBeUndefined();
  expect(result.current.rows.map((row) => row.id)).toEqual(["a"]);
});
