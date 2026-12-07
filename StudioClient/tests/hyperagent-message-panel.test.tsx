// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationTurn } from "../src/features/hyperagent/ConversationTurn";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { InputHistory } from "../src/features/hyperagent/ObjectiveConversation";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
const ok = (data: unknown) => ({ status: 200, headers: {}, data });

it("keeps a settled negative decision in its own conversation without an acceptance report", async () => {
  bridge.request.mockResolvedValue(ok({ items: [] }));
  const objective = { id: "release", synthesis: { status: "blocked", reason: "workspace_acceptance_incomplete",
    assessment_digest: "sha256:current" } };
  const history = (id: string) => <InputHistory id={id} epoch="db" onLatest={0} settledObjective={objective} />;
  const view = mount(history("release"));
  const log = within(screen.getByRole("log"));
  expect(await log.findByText("Delivery did not pass acceptance")).toBeTruthy();
  expect(log.queryByRole("button", { name: "View acceptance report" })).toBeNull();
  view(history("another"));
  expect(log.queryByText("Delivery did not pass acceptance")).toBeNull();
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function mount(content: ReactNode, context = clientContext()) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const wrap = (view: ReactNode) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>{view}</ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(wrap(content));
  return (next: ReactNode) => view.rerender(wrap(next));
}

it("inserts older conversation turns above the current messages", async () => {
  bridge.request.mockImplementation(async (op, options) => {
    if (op !== "listHyperConversationTurns") return ok({ items: [] });
    const older = !!options.query?.cursor;
    return ok({
      items: [{ id: older ? "older" : "recent", status: "reply",
        text: older ? "Older question" : "Recent question", reply: older ? "Older answer" : "Recent answer",
        created_at: older ? "2026-12-05T01:00:00Z" : "2026-12-05T02:00:00Z" }],
      ...(older ? {} : { next_cursor: "older-turn", snapshot_cursor: "history" }),
    });
  });
  mount(<InputHistory id="" conversation="chat" epoch="db" onLatest={0} />);
  const log = within(screen.getByRole("log"));
  const recent = await log.findByText("Recent answer");
  fireEvent.click(log.getByRole("button", { name: "Load older messages" }));
  const older = await log.findByText("Older answer");
  expect(log.getByText("Recent answer")).toBe(recent);
  expect(older.compareDocumentPosition(recent) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(log.queryByRole("button", { name: "Next page" })).toBeNull();
});

it("shows a concise workspace update and opens its original conversation", async () => {
  const context = clientContext();
  const update = {
    id: "notice", objective_id: "release", purpose: "workspace_report", state: "recorded",
    published_at: "2026-12-05T02:00:00Z",
    source: { id: "report", kind: "workspace_report", report_kind: "result", workspace_name: "Web",
      workspace_id: "web", session_id: "workspace-chat",
      label: "The release is ready. " + "Technical details. ".repeat(30) },
  };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<InputHistory id="release" epoch="db" onLatest={0} settledObjective={{ id: "release" }} />, context);
  const log = within(screen.getByRole("log"));
  const excerpt = await log.findByText(/^The release is ready\./);
  expect(excerpt.textContent!.length).toBeLessThan(250);
  expect(excerpt.closest(".message.assistant")).toBeTruthy();
  fireEvent.click(log.getByRole("button", { name: "Open workspace conversation · Web" }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("web");
  expect(context.selectSession).toHaveBeenCalledWith("workspace-chat", undefined);
  expect(log.queryByRole("button", { name: "Open workspace report" })).toBeNull();
});

it("explains an invalid coordination reply and keeps its retry on the original message", () => {
  mount(<ConversationTurn row={{ id: "turn", text: "Review the ledger.", status: "failed",
    reason: "structured_validation_failed" }} epoch="db" />);
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain("The model returned an unreadable decision. Retry this message.");
  expect(within(alert).getByRole("button", { name: "Retry" })).toBeTruthy();
});

it("shows accepted chat activity in the assistant turn and replaces it with the formatted reply", () => {
  const turn = { id: "turn", conversation_id: "chat", text: "Review **inventory**", status: "pending" };
  const update = mount(<ConversationTurn row={turn} epoch="db" />);
  const assistant = () => within(screen.getByRole("group", { name: "HyperAgent" }));
  expect(assistant().getByRole("status", { name: "Run activity" }).textContent).toMatch(/reply/i);
  const user = within(screen.getByRole("group", { name: "You" }));
  expect(user.getByRole("strong").textContent).toBe("inventory");
  update(<ConversationTurn row={{ ...turn, activity: "running" }} epoch="db" />);
  expect(assistant().getByRole("status", { name: "Run activity" }).textContent).toBe("Thinking...");
  update(
    <ConversationTurn
      row={{
        ...turn,
        status: "reply",
        reply: "### Inventory review",
        model_ref: "official/model",
        responded_at: "2026-12-01T09:00:00Z",
      }}
      epoch="db"
    />,
  );
  expect(assistant().getByRole("heading", { name: "Inventory review" })).toBeTruthy();
  expect(assistant().getByRole("time").getAttribute("datetime")).toBe("2026-12-01T09:00:00Z");
  expect(assistant().queryByRole("status", { name: "Run activity" })).toBeNull();
});

it("shows planning activity only for the current live instruction and stops it when coordination pauses", async () => {
  const rows = [2, 1].map((revision) => ({
    id: "input-" + revision,
    issuer_kind: "user",
    text: "Request " + revision,
    input_revision: revision,
    planning: { status: "planning", input_revision: revision },
    delivery_state: "planning",
  }));
  bridge.request.mockResolvedValue(ok({ items: rows }));
  const history = (active: boolean) => (
    <InputHistory id="release" epoch="db" onLatest={0} revision={2} liveUpdates={active} />
  );
  const update = mount(history(true));
  const log = within(screen.getByRole("log"));
  await log.findByText("Request 2");
  const activity = log.getByRole("status", { name: "Run activity" });
  expect(activity.textContent).toContain("Thinking...");
  expect(activity.closest('[aria-label="HyperAgent"]')).toBeTruthy();
  update(history(false));
  expect(log.queryByRole("status", { name: "Run activity" })).toBeNull();
});

it("links the current plan to each workspace task's own execution state", async () => {
  const goal = {
    id: "release",
    title: "Release audit",
    input_revision: 1,
    intent: "active",
    closure: "open",
    work_item_count: 102,
    planning: { status: "proposed", input_revision: 1 },
  };
  const targets = ["Service", "Web"].map((name) => ({
    id: "target-" + name,
    state: "registered",
    outcome: "Check " + name,
    workspace: { id: name, name },
    work_item_id: "task-" + name,
    instruction_received: true,
  }));
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "db"]), goal.id);
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "db", enabled: true });
    if (op === "getHyperObjective") return ok(goal);
    if (op === "listHyperObjectiveInputs")
      return ok({
        items: [
          {
            id: "source",
            text: "Check both projects.",
            issuer_kind: "user",
            input_revision: 1,
            planning: { ...goal.planning, summary: "Check the release." },
          },
        ],
      });
    if (op === "listHyperTargetResolutions") return ok({ items: targets });
    if (op === "listHyperTasks" && options.query?.task_id?.includes("task-Web"))
      return ok({
        items: targets.map((row, index) => ({
          id: row.work_item_id,
          objective_id: goal.id,
          workspace_id: row.workspace.id,
          activity: index ? "waiting_approval" : "running",
        })),
      });
    return ok({ items: [] });
  });
  mount(<HyperAgentPage />);
  const log = within(await screen.findByRole("log"));
  const service = within(await log.findByRole("button", { name: "Check Service · Service" }));
  const web = within(log.getByRole("button", { name: "Check Web · Web" }));
  expect(await service.findByText("Running")).toBeTruthy();
  expect(web.getByText("Waiting for approval")).toBeTruthy();
  expect(web.queryByText("Running")).toBeNull();
  const work = log.getByRole("status", { name: "Run activity", description: "Service" });
  expect(work.textContent).toBe("Running...");
});
