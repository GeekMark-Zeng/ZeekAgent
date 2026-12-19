// @vitest-environment jsdom
import type { ReactNode } from "react";
import { useSessionTitleJob } from "../../apps/studio/src/state/use-session-title-job";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { SessionTitleUsage } from "../../apps/studio/src/features/conversation/SessionTitleUsage";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ServiceError } from "../../packages/client-sdk/protocol";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({
  useRunStream: () => ({
    loaded: true,
    run: { id: "r1", status: "succeeded", version: 2 },
    messages: [],
    invocations: [],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    revision: 0,
  }),
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.resetAllMocks();
});
const session = {
  id: "s1",
  version: 1,
  title: "Provisional title",
  active_run_id: "r1",
};
function setup(
  job: () => unknown,
  latest = { ...session, version: 2, title: "Final server title" },
) {
  vi.useFakeTimers();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  context.api.set("getSession", { path: { session_id: "s1" } }, session);
  context.api.watch("listSessions");
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getSessionTitleJob"
        ? job()
        : operation === "getSession"
          ? latest
          : { items: [] },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationPage />
        <SessionTitleUsage sessionId="s1" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}

it("finds a lost title job and refreshes the title and final usage after the first run has finished", async () => {
  let job = {
    id: "title-job",
    kind: "session_title",
    status: "queued",
    version: 1,
    attempts: 0,
    result: null as unknown,
  };
  const context = setup(() => job);
  await act(async () => {});
  expect(
    bridge.request.mock.calls.some(([op]) => op === "getSessionTitleJob"),
  ).toBe(true);
  job = {
    ...job,
    status: "succeeded",
    version: 3,
    result: {
      session_id: "s1",
      title: "Final server title",
      applied: true,
      usage: { total_tokens: 17 },
    },
  };
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1600);
  });
  expect(
    context.api.snapshot(
      context.api.key("getSession", { path: { session_id: "s1" } }),
    ).data,
  ).toMatchObject({ title: "Final server title" });
  expect(screen.getByText(/17/)).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "listSessions")).toBe(
    true,
  );
  const reads = bridge.request.mock.calls.filter(
    ([op]) => op === "getSessionTitleJob",
  ).length;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "getSessionTitleJob"),
  ).toHaveLength(reads);
});

it("preserves the actual manual title when the generated title was not applied", async () => {
  const context = setup(
    () => ({
      id: "title-job",
      kind: "session_title",
      status: "succeeded",
      version: 3,
      attempts: 1,
      result: {
        session_id: "s1",
        title: "Generated but skipped",
        applied: false,
        usage: { total_tokens: null },
      },
    }),
    { ...session, title: "User title", version: 8 },
  );
  await act(async () => {});
  expect(
    context.api.snapshot(
      context.api.key("getSession", { path: { session_id: "s1" } }),
    ).data,
  ).toMatchObject({ title: "User title" });
  expect(screen.getByText("Your manually edited title was kept.")).toBeTruthy();
});

it("keeps conversations without a title job usable without invented usage", async () => {
  const context = setup(() => {
    throw new ServiceError({
      code: "resource_not_found",
      message: "No title job",
      status: 404,
      retryable: false,
    });
  });
  await act(async () => {
    context.api.acceptSessionStart({
      session,
      run: { run_id: "r1" },
    });
  });
  expect(screen.queryByText("No title job")).toBeNull();
  expect(screen.queryByText("Title generation usage")).toBeNull();
  await act(async () => {
    context.api.refresh();
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "getSessionTitleJob"),
  ).toHaveLength(1);
});

it("shows title failure without failing or resending the conversation", async () => {
  const context = setup(() => ({
    id: "title-job",
    kind: "session_title",
    status: "failed",
    version: 3,
    attempts: 1,
    diagnostics: [{ message: "Title model timed out" }],
  }));
  await act(async () => {});
  expect(
    screen.getByText("Title generation failed. Your session is unaffected."),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "View title job" }));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "getJob",
      options: { path: { job_id: "title-job" } },
    }),
  );
  expect(
    bridge.request.mock.calls.some(([op]) =>
      ["createTurn", "createSessionFromMessage", "resumeJob"].includes(op),
    ),
  ).toBe(false);
});

it("does not overwrite a newer cached manual title with an old idempotent receipt", () => {
  const context = clientContext();
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { ...session, version: 8, title: "User title" },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { ...session, version: 8, title: "User title" },
  });
  const selected = context.api.acceptSessionStart({
    session,
    run: { run_id: "r1" },
    title_job_id: "title-job",
  });
  expect(selected.title).toBe("User title");
});

it("refreshes a cached failed title job when its session is reopened", async () => {
  const context = clientContext();
  context.api.set(
    "getSessionTitleJob",
    { path: { session_id: "s1" } },
    { id: "title-job", status: "failed", version: 3 },
  );
  bridge.request.mockImplementation(async (op) => ({
    status: 200,
    headers: {},
    data:
      op === "getSessionTitleJob"
        ? {
            id: "title-job",
            status: "succeeded",
            version: 6,
            result: { applied: true },
          }
        : { ...session, title: "Updated elsewhere", version: 4 },
  }));
  function Observer() {
    useSessionTitleJob("s1", true);
    return null;
  }
  render(
    <ClientTestContext value={context}>
      <Observer />
    </ClientTestContext>,
  );
  await act(async () => {});
  expect(
    context.api.snapshot(
      context.api.key("getSessionTitleJob", { path: { session_id: "s1" } }),
    ).data,
  ).toMatchObject({ status: "succeeded", version: 6 });
  expect(
    context.api.snapshot(
      context.api.key("getSession", { path: { session_id: "s1" } }),
    ).data,
  ).toMatchObject({ title: "Updated elsewhere" });
});

it("stops title polling when the connection goes offline", async () => {
  vi.useFakeTimers();
  const context = clientContext();
  context.api.set(
    "getSessionTitleJob",
    { path: { session_id: "s1" } },
    { id: "title-job", status: "queued", version: 1 },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { id: "title-job", status: "queued", version: 1 },
  });
  function Observer() {
    useSessionTitleJob("s1", true);
    return null;
  }
  const view = render(
    <ClientTestContext value={context}>
      <Observer />
    </ClientTestContext>,
  );
  await act(async () => {});
  view.rerender(
    <ClientTestContext value={{ ...context, connected: false }}>
      <Observer />
    </ClientTestContext>,
  );
  const reads = bridge.request.mock.calls.length;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(bridge.request).toHaveBeenCalledTimes(reads);
});
