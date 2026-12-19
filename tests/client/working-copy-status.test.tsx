// @vitest-environment jsdom
import type { ReactNode } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { ChangesPanel } from "../../apps/studio/src/features/changes/ChangesPanel";
import { JobMonitor } from "../../apps/studio/src/features/shared/JobMonitor";
import { WorkingCopyNotice } from "../../apps/studio/src/features/changes/WorkingCopyNotice";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({
  useRunStream: () => ({
    loaded: false,
    run: {},
    messages: [],
    invocations: [],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    revision: 0,
  }),
}));

const session = {
  id: "s1",
  workspace_id: "workspace",
  working_copy_id: "copy",
  active_run_id: "run",
  title: "Greeting",
};
const failed = {
  id: "copy",
  status: "failed",
  job_id: "job",
  diagnostics: [
    { code: "job_failed", message: "The background operation failed." },
  ],
};
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.resetAllMocks();
});
function setup(child: ReactNode, copy = failed, connected = false) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected, selectedSessionId: "s1" });
  context.api.set("getSession", { path: { session_id: "s1" } }, session);
  context.api.set(
    "getRun",
    { path: { run_id: "run" } },
    { id: "run", status: "queued" },
  );
  context.api.set("getWorkingCopy", { path: { copy_id: "copy" } }, copy);
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>{child}</ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, ...view };
}

it.each(["failed", "succeeded"])(
  "omits the %s internal cleanup monitor and its counts",
  (status) => {
    const { context, container } = setup(<JobMonitor id="cleanup" />);
    act(() =>
      context.api.set(
        "getJob",
        { path: { job_id: "cleanup" } },
        {
          id: "cleanup",
          kind: "session_delete",
          status,
          version: 3,
          diagnostics: [{ code: "job_failed", message: "Cleanup details" }],
          result: { messages_deleted: 500, artifacts_deleted: 200 },
        },
      ),
    );
    expect(container.textContent).toBe("");
    expect(screen.queryByRole("button", { name: "Resume job" })).toBeNull();
  },
);

it("does not claim a reply is queued before workspace state is known", () => {
  setup(<WorkingCopyNotice copyId="copy" copy={{}} />);
  expect(screen.queryByText("Preparing workspace")).toBeNull();
  expect(
    screen.queryByText(
      "The reply is queued while CoreService records the workspace baseline.",
    ),
  ).toBeNull();
});

it("explains the failed preparation in the conversation and opens the exact job", () => {
  const { context } = setup(<ConversationPage />);
  expect(screen.getByRole("alert").textContent).toContain(
    "Workspace preparation failed",
  );
  expect(screen.getByText("The background operation failed.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "View preparation job" }));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "getJob",
      options: { path: { job_id: "job" } },
    }),
  );
});

it("does not offer change capture while the working copy is unavailable", () => {
  setup(<ChangesPanel session={session} />);
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  expect(screen.queryByText("No changes captured.")).toBeNull();
  expect(screen.queryByRole("button", { name: "Capture changes" })).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain(
    "Workspace preparation failed",
  );
});

it("observes preparation independently of run events and stops polling when ready", async () => {
  vi.useFakeTimers();
  let copy = { ...failed, status: "preparing", diagnostics: [] };
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getWorkingCopy"
        ? copy
        : operation === "getSession"
          ? session
          : operation === "getRun"
            ? { id: "run", status: "queued" }
            : { items: [] },
  }));
  setup(<ConversationPage />, copy, true);
  await act(async () => {});
  expect(screen.getByText("Preparing workspace")).toBeTruthy();
  copy = { ...copy, status: "ready" };
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500);
  });
  expect(screen.queryByText("Preparing workspace")).toBeNull();
  const reads = bridge.request.mock.calls.filter(
    ([operation]) => operation === "getWorkingCopy",
  ).length;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "getWorkingCopy",
    ),
  ).toHaveLength(reads);
});

it("offers explicit failed-job recovery with the current job version", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set(
    "getJob",
    { path: { job_id: "job" } },
    { id: "job", kind: "working_copy", status: "failed", version: 3 },
  );
  context.api.set(
    "listJobOperations",
    { path: { job_id: "job" } },
    { items: [] },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <JobMonitor id="job" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Resume job" }));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "resumeJob",
      options: { path: { job_id: "job" }, headers: { "If-Match": '"3"' } },
      initial: { expected_version: 3 },
    }),
  );
});

it.each(["running", "aborted", "failed"])(
  "blocks job recovery while an operation is %s",
  (status) => {
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    const context = clientContext({ connected: false });
    context.api.set(
      "getJob",
      { path: { job_id: "job" } },
      { id: "job", kind: "working_copy", status: "failed", version: 3 },
    );
    context.api.set(
      "listJobOperations",
      { path: { job_id: "job" } },
      { items: [{ id: "operation", status }] },
    );
    render(
      <PreferencesProvider>
        <ClientTestContext value={context}>
          <JobMonitor id="job" />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    const button = screen.getByRole("button", {
      name: "Resume job",
    }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    expect(context.openAction).not.toHaveBeenCalled();
  },
);
