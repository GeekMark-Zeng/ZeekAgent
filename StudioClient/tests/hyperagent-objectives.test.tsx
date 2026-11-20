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
