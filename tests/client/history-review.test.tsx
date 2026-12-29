// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../../apps/studio/src/App";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientProvider } from "../../apps/studio/src/state/ClientProvider";

const bridge = vi.hoisted(() => ({
  configureConnection: vi.fn(),
  request: vi.fn(),
  subscribe: vi.fn(),
  desktopAvailable: () => true,
  desktopWindow: () => null,
}));

vi.mock("../../packages/desktop-bridge/channel-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../packages/desktop-bridge/channel-client")>()),
  ...bridge,
}));
vi.mock("../../apps/studio/src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => <textarea aria-label="Live editor" />,
}));

const diagnostic = { diagnostics: [{ code: "history_review", details: { read_only: true } }] };
const message = {
  id: "m",
  role: "assistant",
  session_id: "s",
  status: "completed",
  content_blocks: [
    { type: "text", text: "Archived **result**. [Run](https://example.org) ![icon](https://example.org/x)" },
  ],
};

function start(data: Record<string, unknown> = {}) {
  const service: Record<string, unknown> = {
    getHealth: diagnostic,
    getCapabilities: diagnostic,
    listWorkspaces: { items: [{ id: "w", name: "Frozen repo", root_path: "C:/project" }] },
    listSessions: { items: [{ id: "s", workspace_id: "w", title: "Project history" }] },
    listMessages: { items: [message] },
    ...data,
  };
  bridge.request.mockImplementation(async (operation: string) => ({
    data: service[operation] ?? { items: [] },
    status: 200,
    headers: {},
  }));
  return render(
    <PreferencesProvider>
      <ClientProvider>
        <App />
      </ClientProvider>
    </PreferencesProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("innerWidth", 1440);
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.configureConnection.mockResolvedValue({ mode: "external", endpoint: "http://127.0.0.1:8123/" });
  bridge.subscribe.mockImplementation((_scope, receive) => {
    queueMicrotask(() => receive({ type: "stream_state", state: "connected" }));
    return () => {};
  });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

it("opens the frozen history without a live stream, service settings, providers or editing controls", async () => {
  start();
  await waitFor(() => expect(bridge.request.mock.calls.some(([op]) => op === "listSessions")).toBe(true));
  expect(
    bridge.request.mock.calls
      .map(([operation]) => operation)
      .filter(
        (operation) =>
          ![
            "getHealth",
            "getCapabilities",
            "listWorkspaces",
            "listSessions",
            "listMessages",
            "getSession",
          ].includes(operation),
      ),
  ).toEqual([]);
  expect(bridge.subscribe).not.toHaveBeenCalled();
  expect(screen.getByText("Read-only history")).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "New session" })).toBeNull();
});

it("keeps a capabilities-only history frozen, with inert links and no embedded media", async () => {
  start({ getHealth: { diagnostics: [] } });
  await screen.findByText("result");
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.queryByLabelText("Live editor")).toBeNull();
  expect(bridge.subscribe).not.toHaveBeenCalled();
});

it.each([
  ["workspace_readonly", "trusted_local", "Workspace read-only", "Trusted local"],
  ["workspace_full", "isolated", "Workspace access", "Isolated"],
  ["full", "trusted_local", "Full access", "Trusted local"],
])("labels %s as the saved permission while the snapshot stays read-only", async (level, mode, permission, execution) => {
  start({
    listSessions: { items: [{ id: "s", title: "Past work", permission_level: level, execution_mode: mode }] },
  });
  const settings = within(await screen.findByLabelText("Saved session settings"));
  expect(settings.getByText("Saved permissions").nextElementSibling?.textContent).toBe(permission);
  expect(settings.getByText("Saved execution mode").nextElementSibling?.textContent).toBe(execution);
  expect(screen.getByText("Read-only history")).toBeTruthy();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperAgent")).toBe(false);
});

it.each([
  ["explicit", "saved/worker", "saved/worker"],
  ["explicit", "provider_0123456789abcdef0123456789abcdef/team/worker", "team/worker"],
  ["user_default", null, "User default"],
])("shows the %s coordinator setting even without recorded conversations", async (source, model, expected) => {
  start({
    getHyperAgent: {
      model_source: source,
      coordinator_model_ref: model,
      model_status: "unavailable",
      model_reason: "read_only_review",
      effective_model_ref: null,
      dispatch_enabled: false,
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "HyperAgent" }));
  const state = within(await screen.findByLabelText("Coordination settings"));
  const status = await state.findByText("Read only");
  expect(status.getAttribute("data-tooltip")).toBe("read_only_review");
  expect(state.queryByText("read_only_review")).toBeNull();
  const saved = state.getByText("Saved coordination model").nextElementSibling;
  expect(saved?.textContent).toBe(expected);
  if (model && model !== expected) expect(saved?.getAttribute("data-tooltip")).toBe(model);
  expect(state.queryByRole("button")).toBeNull();
  expect(bridge.request.mock.calls.every(([op]) => [
    "getHealth", "getCapabilities", "listSessions", "listMessages", "listHyperConversations", "getHyperAgent",
  ].includes(op))).toBe(true);
});

it("does not present an active coordinator response as a saved review model", async () => {
  start({
    getHyperAgent: {
      model_source: "explicit",
      coordinator_model_ref: "unconfirmed/model",
      effective_model_ref: "live/model",
      model_status: "ready",
      dispatch_enabled: true,
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "HyperAgent" }));
  const state = within(await screen.findByLabelText("Coordination settings"));
  await state.findByText("Not reported");
  expect(state.queryByText(/unconfirmed|live\/model|read_only_review/)).toBeNull();
  expect(bridge.subscribe).not.toHaveBeenCalled();
});

it("allows explicit reconnection from a reviewed snapshot to the normal Studio", async () => {
  start();
  fireEvent.click(await screen.findByRole("button", { name: "Service connection" }));
  const dialog = within(screen.getByRole("dialog", { name: "Service connection" }));
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [] } });
  fireEvent.click(dialog.getByRole("button", { name: "Connect" }));
  await screen.findByLabelText("Live editor");
  expect(bridge.subscribe).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("Read-only history")).toBeNull();
});

it("does not unlock editing or open any listings if the service supplies an invalid review flag", async () => {
  start({ getHealth: { diagnostics: [{ code: "history_review", details: { read_only: "true" } }] } });
  await screen.findByText("The read-only history diagnostic is invalid.");
  expect(bridge.request.mock.calls.map(([key]) => key)).toEqual(["getHealth", "getCapabilities"]);
  expect(screen.queryByLabelText("Live editor")).toBeNull();
});

it("renders only the workspace snapshot and session list when a workspace is selected", async () => {
  start();
  const nav = within(await screen.findByRole("navigation", { name: "Main navigation" }));
  fireEvent.click(nav.getByRole("button", { name: "Workspaces" }));
  await screen.findByText("C:/project");
  const project = within(screen.getByRole("main"));
  fireEvent.click(await project.findByRole("button", { name: "Project history" }));
  await screen.findByText("result");
  expect(bridge.request).toHaveBeenCalledWith("listSessions", { query: { workspace_id: "w", archived: false } });
  expect(bridge.request.mock.calls.some(([op]) => op === "getWorkspaceAvailability")).toBe(false);
});

it("opens the recorded file from a checkpoint and preserves its identity across the diff", async () => {
  start({
    listCheckpoints: {
      items: [
        {
          source_run_id: "run",
          checkpoint_ref: { checkpoint_id: "cp" },
          superstep: 7,
          changed_paths: ["sample.ts"],
          changed_path_count: 1,
          recoverable: true,
          outcome_counts: { passed: 1 },
        },
      ],
    },
    getRunChangeDiff: { path: "sample.ts", diff: "@@ -1 +1 @@\n-old\n+new\n" },
  });
  fireEvent.click(await screen.findByRole("tab", { name: "Checkpoints" }));
  const path = await screen.findByRole("button", { name: "sample.ts" });
  expect(screen.queryByRole("button", { name: /recover|restore|resume/i })).toBeNull();
  fireEvent.click(path);
  await screen.findByLabelText("File diff");
  expect(bridge.request).toHaveBeenCalledWith("getRunChangeDiff", {
    path: { run_id: "run" },
    query: { path: "sample.ts", view: "diff", checkpoint_id: "cp" },
  });
  expect(bridge.request.mock.calls.some(([op]) => op === "getWorkspaceGitDiff")).toBe(false);
});

it("does not try an artifact preview or Git fallback when a recorded comparison is omitted", async () => {
  start({
    listSessionRuns: { items: [{ id: "run", status: "succeeded" }] },
    getRunChanges: { run_id: "run", revision: "4", files: [{ path: "asset.png", after_artifact_id: "blob" }] },
    getRunChangeDiff: { path: "asset.png", binary: true, omitted_reason: "binary" },
  });
  fireEvent.click(await screen.findByRole("tab", { name: "Changes" }));
  await screen.findByText("Binary content has no text diff.");
  expect(screen.queryByRole("button", { name: "Inspect recorded files" })).toBeNull();
  expect(bridge.request).toHaveBeenCalledWith("getRunChangeDiff", {
    path: { run_id: "run" },
    query: { path: "asset.png", view: "diff", revision: "4" },
  });
});

it("reads a HyperAgent thread, objective and workspace report without marking it read or granting actions", async () => {
  start({
    listHyperConversations: { items: [{ id: "hc", title: "Release review", latest_objective_id: "goal" }] },
    listHyperConversationTurns: { items: [{ id: "turn", text: "Can we proceed?", reply: "Hold the release." }] },
    listHyperObjectives: { items: [{ id: "goal", title: "Evaluate rollout", review_required: true }] },
    getHyperObjective: { id: "goal", review_required: true, synthesis: { summary: "Stale conclusion" } },
    listHyperObjectiveInputs: { items: [{ id: "i", text: "Use data from the release workspace." }] },
    listHyperTasks: {
      items: [{ id: "task", workspace_id: "w", workspace_name: "Release team", activity: "stopped" }],
    },
    getHyperTask: { id: "task", workspace_id: "w", objective_id: "goal", session_id: "s" },
    listHyperTaskReports: { items: [{ id: "report", summary: "A task failed." }] },
    getSession: { id: "s", workspace_id: "w", title: "Workspace history" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "HyperAgent" }));
  await screen.findByText("Hold the release.");
  fireEvent.click(await screen.findByRole("button", { name: /Release team/ }));
  await screen.findByText("A task failed.");
  expect(screen.queryByText("Stale conclusion")).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: "Open workspace session" }));
  await screen.findByText("Workspace history");
  expect(bridge.request.mock.calls.every(([op]) => /^(list|get)/.test(op))).toBe(true);
});

it("keeps standalone historical instructions, linked turns and recorded progress in one transcript", async () => {
  start({
    listHyperConversations: { items: [{ id: "hc", title: "Older conversation" }] },
    listHyperConversationTurns: {
      items: [{ id: "turn", input_id: "2", text: "Follow up.", created_at: "2026-11-02" }],
    },
    listHyperConversationInputs: {
      items: [
        { id: "2", text: "Follow up.", created_at: "2026-11-02" },
        { id: "1", text: "Original work order.", created_at: "2026-11-01" },
      ],
    },
    listHyperNotifications: {
      items: [
        {
          id: "r",
          objective_id: "g",
          purpose: "stage",
          state: "recorded",
          published_at: "2026-11-03",
          stage_previews: [{ kind: "message", label: "Report attached." }],
        },
        {
          id: "q",
          objective_id: "g",
          purpose: "stage",
          state: "unavailable",
          published_at: "2026-11-03",
          stage_previews: [{ kind: "message", label: "Withdrawn result" }],
        },
      ],
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "HyperAgent" }));
  await screen.findByText("Original work order.");
  expect(screen.getAllByText("Follow up.")).toHaveLength(1);
  await screen.findByText("Report attached.");
  expect(screen.queryByText("Withdrawn result")).toBeNull();
});

it("renders a recorded question without an answer form or an enabled tool", async () => {
  start({
    listMessages: {
      items: [
        message,
        {
          id: "question",
          role: "assistant",
          session_id: "s",
          status: "completed",
          content_blocks: [{ type: "tool_call", tool_name: "ask_user", data: { prompt: "Keep the note?" } }],
        },
      ],
    },
  });
  await screen.findByText("Keep the note?");
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: /submit|reply/i })).toBeNull();
});

it("keeps the full assignment metadata outside the message body in a linked workspace", async () => {
  const shared = { session_id: "s", turn_id: "t", status: "completed" };
  start({
    listMessages: {
      items: [
        {
          ...shared,
          role: "user",
          id: "m1",
          source_ids: ["input"],
          content_blocks: [
            {
              type: "text",
              text: "Review release notes.",
              data: { kind: "coordination_source_excerpt", input_id: "input" },
            },
          ],
        },
        {
          ...shared,
          role: "coordinator",
          agent_name: "HyperAgent",
          source_ids: ["input", "receipt"],
          id: "m2",
          content_blocks: [{ type: "text", text: "Review project.\nTechnical assignment details only." }],
        },
      ],
    },
  });
  await screen.findByText("Review release notes.");
  expect(screen.queryByText(/Technical assignment details only/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Assignment details" }));
  expect(screen.getByRole("dialog").textContent).toContain("Technical assignment details only.");
});

it("keeps the run and tool result together as a read-only, collapsed trace", async () => {
  const shared = { session_id: "s", turn_id: "t", invocation_id: "i", status: "completed" };
  start({
    listMessages: {
      items: [
        {
          ...shared,
          role: "assistant",
          id: "m1",
          content_blocks: [
            { type: "tool_call", tool_call_id: "read", tool_name: "read_file", data: { path: "README.md" } },
          ],
        },
        {
          ...shared,
          role: "tool",
          id: "m2",
          content_blocks: [
            { type: "tool_result", tool_call_id: "read", tool_name: "read_file", text: "Captured bytes" },
          ],
        },
        message,
      ],
    },
  });
  await screen.findByText("result");
  expect(screen.queryByText("Captured bytes")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /tool activity.*read file/i }));
  await screen.findByText("Captured bytes");
});

it("does not append duplicate records from a continuation carrying the same snapshot token", async () => {
  start({ listMessages: { items: [message], next_cursor: "next", snapshot_cursor: "snapshot" } });
  const load = await screen.findByRole("button", { name: "Load more" });
  bridge.request.mockResolvedValueOnce({
    status: 200,
    headers: {},
    data: {
      items: [message],
      snapshot_cursor: "snapshot",
      next_cursor: null,
    },
  });
  fireEvent.click(load);
  await screen.findByRole("alert");
  expect(screen.getAllByText("result")).toHaveLength(1);
  expect(bridge.request).toHaveBeenLastCalledWith(
    "listMessages",
    expect.objectContaining({ path: { session_id: "s" }, query: { cursor: "next", snapshot_cursor: "snapshot" } }),
  );
});

it("offers local appearance settings without opening service settings in history review", async () => {
  start();
  await screen.findByText("result");
  fireEvent.click(screen.getByRole("button", { name: "Settings" }));
  const settings = within(screen.getByRole("dialog", { name: "Appearance" }));
  fireEvent.click(settings.getByRole("radio", { name: "Ruby Red" }));
  expect(document.documentElement.dataset.palette).toBe("ruby");
  fireEvent.click(settings.getByRole("button", { name: "Close" }));
  expect(screen.getByText("result")).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => /Settings|Provider/.test(op))).toBe(false);
});
