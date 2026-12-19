// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => { cleanup(); localStorage.clear(); vi.resetAllMocks(); });

it("identifies missing owners and the pending workspace choice when other work has finished", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "db"]), "release");
  const goal = { id: "release", title: "Release review", intent: "active", closure: "open",
    work_item_count: 3, unassigned_required: 2, input_revision: 1, planning: { status: "proposed", input_revision: 1 } };
  bridge.request.mockImplementation(async (operation, options) => {
    let data: unknown = { items: [] };
    if (operation === "getHyperAgent") data = { database_epoch: "db", enabled: true };
    if (operation === "getHyperObjective") data = goal;
    if (operation === "listHyperNotifications" && options.query?.objective_id === goal.id) data = { items: [{
      id: "decision", purpose: "workspace_choice", state: "pending", objective_id: goal.id,
      published_at: "2026-11-21T04:00:00Z", semantic_revision: 1, read_revision: 0,
      source: { kind: "target", id: "unowned", label: "Make the release recommendation" },
    }] };
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}><HyperAgentPage /></ClientTestContext>
  </PreferencesProvider>);
  expect(await screen.findByText("Acceptance owners still needed (2)")).toBeTruthy();
  const log = within(screen.getByRole("log"));
  expect(await log.findByText("Make the release recommendation")).toBeTruthy();
  expect(log.getByRole("button", { name: "Choose a workspace" })).toBeTruthy();
  expect(log.getAllByText("Choose a workspace")).toHaveLength(1);
});
