// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { WorkspaceTargets } from "../src/features/hyperagent/WorkspaceTargets";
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

it("keeps the registered recipient visible and discloses its path and original assignment actions", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <WorkspaceTargets
          rows={[
            {
              id: "a",
              state: "registered",
              outcome: "Verify the release",
              workspace: { name: "Atlas", root_path: "C:/Atlas" },
              instruction_received: false,
              answer_text: "1",
            },
          ]}
          enabled
          choose={vi.fn()}
          adoptionScope={{ objective: "goal", epoch: "epoch" }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const summary = screen.getByText("Atlas").closest("summary");
  expect(summary?.textContent).toContain("Verify the release");
  expect(summary?.textContent).toContain("Work item registered");
  expect(
    screen.queryByRole("button", { name: "Continue an existing task" }),
  ).toBeNull();
  fireEvent.click(summary!);
  expect((await screen.findByText("C:/Atlas")).closest("details")?.open).toBe(
    true,
  );
  expect(
    screen.getByRole("button", { name: "Continue an existing task" }),
  ).toBeTruthy();
});

it("shows service-wide startup progress, then distinguishes work requiring manual review", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  let phase = "checking";
  const api = clientContext();
  bridge.request.mockImplementation(async (op) => ({
    status: 200,
    headers: {},
    data:
      op === "getHyperAgent"
        ? {
            database_epoch: "epoch",
            startup_recovery: {
              phase,
              total: 1000,
              remaining: phase === "checking" ? 15 : 0,
              needs_review: phase === "checking" ? 0 : 2,
            },
          }
        : { items: [] },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={api}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const progress = await screen.findByRole("progressbar", {
    name: "Startup checks",
  });
  expect(progress.getAttribute("aria-valuenow")).toBe("985");
  expect(progress.getAttribute("aria-valuemax")).toBe("1000");
  phase = "completed";
  await waitFor(() => expect(screen.queryByRole("progressbar")).toBeNull(), {
    timeout: 4000,
  });
  expect(await screen.findByText("2 flagged for manual review at startup")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Workspace directory" }),
  ).toBeTruthy();
});
