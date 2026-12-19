// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(language = "en") {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language }));
  const context = clientContext();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}
const ok = (data: unknown) => ({ status: 200, headers: {}, data });

it("adds substantiated stage results, blockers, and delivery replies to the conversation in time order", async () => {
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "epoch"]), "goal");
  const notice = entry("live");
  const source = { ...notice.source, id: "reply", kind: "message", label: "Ledger balanced." };
  const stage = { ...entry("batch"), purpose: "stage", source_count: 1, source: null, state: "recorded",
    published_at: "2026-11-21T02:00:00Z", stage_previews: [source] };
  const early = { ...stage, id: "early", purpose: "workspace_report", stage_previews: [],
    published_at: "2026-11-21T01:00:00Z", source: { ...source, id: "live-result", kind: "workspace_report",
      report_kind: "result", label: "The checked opening balance is 20." } };
  const final = { ...entry("delivery"), purpose: "final", state: "recorded", source: null };
  const completion = { id: final.id, outcome_count: 1, published_at: "2026-11-21T05:00:00Z",
    synthesis: { status: "verified", summary: "Both ledgers reconcile." } };
  const incoming = { ...entry("other"), objective_id: "another" };
  let published = false;
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return ok({ id: "goal", title: "Check both ledgers", completion });
    if (op === "listHyperObjectiveInputs") return ok({ items: [
      { id: "followup", input_revision: 2, text: "Check the West ledger too.", created_at: "2026-11-21T03:00:00Z" },
      { id: "first", input_revision: 1, text: "Reconcile the ledgers.", created_at: "2026-11-21T00:00:00Z",
        completions: [completion] },
    ] });
    if (op === "listHyperNotifications") return ok({ unread_count: 1, items:
      options.query.limit === 0 || !published ? [] : [final, notice, stage, incoming, early],
    });
    if (op === "listHyperNotificationSources") return ok({ items: [{ source }] });
    return ok({ items: [] });
  });
  const { api } = setup();
  const log = await screen.findByRole("log");
  await within(log).findByText("Reconcile the ledgers.");
  published = true;
  api.refresh("listHyperNotifications", { objective_id: "goal" });
  const stageReply = (await within(log).findByText("Ledger balanced.")).closest(".message.assistant");
  const earlyReply = (await within(log).findByText(early.source.label)).closest(".message.assistant")!;
  expect(within(earlyReply as HTMLElement).getByText("Awaiting acceptance")).toBeTruthy();
  expect(within(earlyReply as HTMLElement).queryByText("Decision requested")).toBeNull();
  const blockerReply = within(log).getByText("Review live").closest(".message.assistant");
  expect(stageReply?.getAttribute("aria-label")).toBe("HyperAgent");
  expect(blockerReply?.previousElementSibling?.getAttribute("datetime")).toBe(notice.published_at);
  expect(within(log).queryByText("Review other")).toBeNull();
  expect(within(log).getByRole("button", { name: "Review approval" })).toBeTruthy();
  const conversation = log.textContent!;
  expect(conversation).toMatch(/Reconcile the ledgers\..*opening balance is 20\..*Ledger balanced\..*Check the West ledger too\..*Review live.*Both ledgers reconcile\./s);
  expect(within(log).getAllByText("Both ledgers reconcile.")).toHaveLength(1);
  expect(within(log).queryByText("Objective delivered")).toBeNull();
  expect(screen.queryByRole("region", { name: "HyperAgent updates" })).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "markHyperNotificationRead")).toBe(false);
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperNotificationSources")).toBe(false);

  expect(screen.queryByRole("button", { name: "Coordination notifications" })).toBeNull();
  expect(screen.getByRole("textbox", { name: "Message HyperAgent" })).toBeTruthy();
});

const entry = (id: string) => ({
  id,
  objective_id: "goal",
  objective_title: "Check both ledgers",
  purpose: "approval",
  state: "pending",
  semantic_revision: 3,
  read_revision: 0,
  published_at: "2026-11-21T04:00:00Z",
  source: {
    kind: "approval",
    id: "approval-" + id,
    version: 5,
    run_id: "run",
    generation: 2,
    workspace_id: "west",
    workspace_name: "West ledger",
    session_id: "session",
    label: "Review " + id,
  },
});


function openGoal(language = "en") {
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "epoch"]), "goal");
  return setup(language);
}

it("keeps a read but unanswered approval actionable and leaves the resolved reply in the transcript", async () => {
  const pending = { ...entry("waiting"), read_revision: 3 };
  const resolved = { ...entry("settled"), state: "resolved", source: null };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return ok({ id: "goal", title: "Check ledgers" });
    if (op === "listHyperNotifications")
      return ok({ items: options.query.pending_only ? [pending] : [resolved, pending] });
    return ok({ items: [] });
  });
  const client = openGoal();
  const log = within(await screen.findByRole("log"));
  expect(await log.findByText(/Resolved/)).toBeTruthy();
  const bubble = (await log.findByText("Review waiting")).closest<HTMLElement>(".message")!;
  fireEvent.click(within(bubble).getByRole("button", { name: "Review approval" }));
  expect(client.selectWorkspace).toHaveBeenCalledWith("west");
  expect(client.selectSession).toHaveBeenCalledWith("session", {
    kind: "approval", id: "approval-waiting", version: 5, runId: "run", generation: 2,
  });
  expect(bridge.request.mock.calls.some(([op]) => /approve|resolveApproval/i.test(op))).toBe(false);
});

it("opens the requesting workspace from its decision message", async () => {
  const source = { kind: "workspace_report", id: "report", task_id: "work", workspace_id: "west",
    workspace_name: "West ledger", session_id: "chat", label: "Confirm the export version." };
  const notice = { ...entry("decision"), purpose: "workspace_report", state: "recorded", source };
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return ok({ id: "goal", title: "Check ledgers" });
    return ok({ items: op === "listHyperNotifications" ? [notice] : [] });
  });
  const client = openGoal();
  const log = within(await screen.findByRole("log"));
  const bubble = (await log.findByText(source.label)).closest<HTMLElement>(".message")!;
  fireEvent.click(within(bubble).getByRole("button", { name: "Open workspace conversation · West ledger" }));
  expect(client.selectWorkspace).toHaveBeenCalledWith("west");
  expect(client.selectSession).toHaveBeenCalledWith("chat", undefined);
});

it("uses the interface locale for a workspace message's time divider", async () => {
  const notice = entry("localized");
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return ok({ id: "goal", title: "Check ledgers" });
    return ok({ items: op === "listHyperNotifications" ? [notice] : [] });
  });
  openGoal("zh-CN");
  const log = await screen.findByRole("log");
  await within(log).findByText("Review localized");
  const divider = log.querySelector("time")!;
  expect(divider.dateTime).toBe(notice.published_at);
  expect(divider.title).toBe(new Date(notice.published_at).toLocaleString("zh-CN"));
  expect(log.querySelector<HTMLTimeElement>(".message footer time")?.dateTime).toBe(notice.published_at);
});

it("loads additional stage sources on demand and opens the recorded reply version", async () => {
  const source = { kind: "message", id: "message-a", workspace_id: "ws", workspace_name: "West",
    session_id: "source-session", run_id: "local-run", generation: 4, version: 6, digest: "sha256:original" };
  const stage = { ...entry("stage"), purpose: "stage", state: "recorded", source: null, source_count: 2,
    stage_previews: [source] };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return ok({ id: "goal", title: "Compare ledgers" });
    if (op === "listHyperNotifications") return ok({ items: [stage] });
    if (op === "listHyperNotificationSources") return ok(options.query.cursor
      ? { items: [{id: "b", source: { ...source, id: "message-b", workspace_name: "East", session_id: "east-chat" }}] }
      : { items: [{id: "a", source}], next_cursor: "next" });
    return ok({ items: [] });
  });
  const client = openGoal();
  const log = within(await screen.findByRole("log"));
  const toggle = await log.findByRole("button", { name: "Show more workspaces" });
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperNotificationSources")).toBe(false);
  fireEvent.click(toggle);
  fireEvent.click(await log.findByRole("button", { name: "Load more workspaces" }));
  fireEvent.click(await log.findByRole("button", {name: "Open workspace conversation · East"}));
  expect(log.getByRole("button", { name: "Open workspace conversation · West" })).toBeTruthy();
  expect(client.selectSession).toHaveBeenCalledWith("east-chat", {
    kind: "message", id: "message-b", version: 6, digest: "sha256:original", runId: "local-run", generation: 4,
  });
});
