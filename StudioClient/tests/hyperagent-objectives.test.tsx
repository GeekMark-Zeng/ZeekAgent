// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.resetAllMocks();
});

function setup() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ workspaceId: "an-unrelated-workspace" });
  const view = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>
  );
  render(view());
  return { context, view };
}
const reply = (data: unknown) => ({ status: 200, headers: {}, data });

it("loads user model choices on demand and saves the global choice with its revision", async () => {
  const state = {
    database_epoch: "model-epoch",
    config_revision: 3,
    coordinator_model_ref: null,
    effective_model_ref: "user/first",
    model_status: "ready",
  };
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "getHyperAgent") return reply(state);
    if (operation === "listProviders")
      return reply({
        items: [
          {
            id: "provider-two",
            enabled: true,
            definition: { name: "Desk", model_profiles: [{ name: "second" }] },
          },
        ],
      });
    return reply({});
  });
  setup();
  const picker = await screen.findByRole("button", {
    name: "Coordination model",
  });
  expect(picker.textContent).toContain("first");
  expect(bridge.request.mock.calls.some(([op]) => op === "listProviders")).toBe(
    false,
  );
  fireEvent.click(picker);
  fireEvent.click(await screen.findByRole("option", { name: "second · Desk" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("updateHyperAgent", {
      body: {
        database_epoch: "model-epoch",
        coordinator_model_ref: "provider-two/second",
      },
      headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
    }),
  );
  expect(bridge.request).toHaveBeenCalledWith("listProviders", {
    query: { limit: 100 },
  });
});

it("shows a proposal beside its source message and the reason another decision was blocked", async () => {
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "history" });
    if (op === "listHyperObjectives")
      return reply({ items: [{ id: "o", title: "Review totals" }] });
    if (op === "getHyperObjective")
      return reply({
        id: "o",
        title: "Review totals",
        intent: "active",
        version: 5,
      });
    if (op === "listHyperObjectiveInputs")
      return reply({
        items: [
          {
            id: "newer",
            text: "Recheck",
            delivery_state: "blocked",
            planning: {
              status: "blocked",
              reason: "required_source_route_denied",
            },
          },
          {
            id: "first",
            text: "Compare counts",
            delivery_state: "proposed",
            planning: {
              status: "proposed",
              model_ref: "provider_17/first",
              provider_name: "Desk",
              plan: {
                summary: "Review both reports",
                proposals: [
                  {
                    outcome: "Reconcile totals",
                    workspace_reference: "Ledger",
                  },
                ],
              },
            },
          },
        ],
      });
    return reply({});
  });
  setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Objective history" }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Review totals" }));
  const first = (await screen.findByText("Compare counts")).closest("article");
  expect(first?.textContent).toContain("Reconcile totals");
  expect(first?.textContent).toContain("first · Desk");
  expect(first?.textContent).not.toContain("provider_17");
  expect(first?.querySelector('[title="provider_17/first"]')).not.toBeNull();
  expect(first?.textContent).toContain("Ledger");
  expect(screen.getByText("Recheck").closest("article")?.textContent).toContain(
    "Earlier messages are restricted to their original model route.",
  );
});

it("reads the current stop state when a previously viewed objective is opened again", async () => {
  let intent = "active";
  const objective = () => ({
    id: "revisited",
    title: "Check refunds",
    version: intent === "active" ? 1 : 2,
    intent,
    closure: "open",
    work_item_count: 0,
    unassigned_required: 1,
  });
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "revisit" });
    if (op === "listHyperObjectives") return reply({ items: [objective()] });
    if (op === "getHyperObjective") return reply(objective());
    return reply({ items: [] });
  });
  setup();
  async function open() {
    fireEvent.click(
      await screen.findByRole("button", { name: "Objective history" }),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Check refunds" }),
    );
  }
  await open();
  await screen.findByRole("button", { name: "Pause coordination" });
  fireEvent.click(screen.getByRole("button", { name: "New objective" }));
  intent = "stopped";
  await open();
  await screen.findByText("This objective was stopped.");
  expect(
    (
      screen.getByRole("textbox", {
        name: "Message HyperAgent",
      }) as HTMLTextAreaElement
    ).disabled,
  ).toBe(true);
});

it("retries the same global submission after a lost response and opens its durable message on restart", async () => {
  const original = "  Compare the two contracts.\n";
  const objective = {
    id: "obj",
    title: "Compare the two contracts.",
    intent: "active",
    closure: "open",
    work_item_count: 0,
    unassigned_required: 1,
    version: 1,
  };
  const keys: string[] = [];
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getHyperAgent")
      return reply({ database_epoch: "original-epoch" });
    if (operation === "listHyperObjectives")
      return reply({ items: keys.length ? [objective] : [] });
    if (operation === "getHyperObjective") return reply(objective);
    if (operation === "listHyperObjectiveInputs")
      return reply({
        items: [
          {
            id: "i1",
            input_revision: 1,
            issuer_kind: "user",
            text: original,
            delivery_state: "pending",
          },
        ],
      });
    if (operation !== "createHyperObjective")
      throw Error("Unexpected workspace operation");
    expect(options.body).toEqual({
      text: original,
      database_epoch: "original-epoch",
    });
    keys.push(options.headers["Idempotency-Key"]);
    if (keys.length === 1) throw Error("Response lost");
    return reply({
      objective_id: "obj",
      input_id: "i1",
      input_revision: 1,
      version: 1,
    });
  });
  const { context, view } = setup();
  const editor = await screen.findByRole("textbox", {
    name: "Message HyperAgent",
  });
  fireEvent.change(editor, { target: { value: original } });
  fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
  expect(keys).toEqual([]);
  fireEvent.keyDown(editor, { key: "Enter" });
  await screen.findByText("Response lost");
  fireEvent.click(screen.getByRole("button", { name: "Retry submission" }));
  await screen.findByRole("button", { name: "Pause coordination" });
  expect(keys).toHaveLength(2);
  expect(keys[1]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
  expect(context.selectWorkspace).not.toHaveBeenCalled();
  cleanup();
  render(view());
  await waitFor(() =>
    expect(screen.getByRole("log").textContent).toContain(original),
  );
  expect(keys).toHaveLength(2);
});

it("keeps the new objective draft separate while browsing another objective and its directory", async () => {
  const other = {
    id: "other",
    title: "Inspect receipts",
    version: 4,
    intent: "paused",
    closure: "open",
    work_item_count: 0,
    unassigned_required: 1,
  };
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "getHyperAgent")
      return reply({ database_epoch: "current" });
    if (operation === "listHyperObjectives") return reply({ items: [other] });
    if (operation === "getHyperObjective") return reply(other);
    if (
      [
        "listHyperWorkspaces",
        "listHyperAgents",
        "listHyperObjectiveInputs",
      ].includes(operation)
    )
      return reply({ items: [] });
    throw Error("Unexpected mutation");
  });
  setup();
  const editor = () =>
    screen.getByRole("textbox", { name: "Message HyperAgent" });
  await screen.findByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor(), { target: { value: "A new objective draft" } });
  fireEvent.click(screen.getByRole("button", { name: "Objective history" }));
  fireEvent.click(
    await screen.findByRole("button", { name: /Inspect receipts/ }),
  );
  expect((editor() as HTMLTextAreaElement).value).toBe("");
  fireEvent.change(editor(), { target: { value: "A separate follow-up" } });
  fireEvent.click(screen.getByRole("button", { name: "Workspace directory" }));
  await screen.findByRole("region", { name: "Workspaces" });
  fireEvent.click(
    screen.getByRole("button", { name: "Objective conversation" }),
  );
  expect((editor() as HTMLTextAreaElement).value).toBe("A separate follow-up");
  fireEvent.click(screen.getByRole("button", { name: "New objective" }));
  expect((editor() as HTMLTextAreaElement).value).toBe("A new objective draft");
});

it("reloads the database epoch on same-address reconnect and isolates the original draft", async () => {
  let epoch = "before-restore";
  const sends: unknown[] = [];
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getHyperAgent") return reply({ database_epoch: epoch });
    if (operation === "createHyperObjective") {
      sends.push(options.body);
      throw Error("Service busy");
    }
    return reply({ items: [] });
  });
  const { context } = setup();
  const first = await screen.findByRole("textbox", {
    name: "Message HyperAgent",
  });
  fireEvent.change(first, {
    target: { value: "Private draft from the old database" },
  });
  epoch = "after-restore";
  act(() => context.api.clear());
  const second = await screen.findByRole("textbox", {
    name: "Message HyperAgent",
  });
  expect((second as HTMLTextAreaElement).value).toBe("");
  fireEvent.change(second, { target: { value: "A new decision" } });
  fireEvent.keyDown(second, { key: "Enter" });
  await screen.findByText("Service busy");
  expect(sends).toEqual([
    { text: "A new decision", database_epoch: "after-restore" },
  ]);
});
