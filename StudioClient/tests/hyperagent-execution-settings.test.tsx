// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkItemExecutionSettings } from "../src/features/hyperagent/WorkItemExecutionSettings";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const item = {
  id: "task",
  objective_id: "goal",
  workspace_id: "workspace",
  run_id: "original",
  management_state: "managed",
  intent: "active",
  objective_intent: "active",
  settings_revision: 4,
  control_epoch: 2,
  objective_control_epoch: 3,
  current_model_ref: "p/first",
  settings_source: "original_instruction",
  permission_ceiling: "workspace_full",
  requested_settings: {
    model_ref: "p/first",
    permission_level: "workspace_full",
  },
};

it("resolves reasoning levels for a stored provider name as well as the resource ID", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: {
      items: [
        {
          id: "provider_123",
          definition: {
            name: "Local",
            model_profiles: [
              {
                name: "first",
                reasoning: true,
                reasoning_effort_levels: ["low", "high"],
              },
            ],
          },
        },
      ],
    },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({})}>
        <WorkItemExecutionSettings
          task={{
            ...item,
            current_model_ref: "Local/first",
            requested_settings: {
              model_ref: "Local/first",
              reasoning_effort: "high",
            },
          }}
          epoch="epoch"
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Edit work-item settings" }),
  );
  expect(await screen.findByRole("slider")).toBeTruthy();
  expect(
    screen.queryByText("Choose a model to configure reasoning effort."),
  ).toBeNull();
});

it("keeps the current model visible and submits the work-item revision with the chosen scope", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockImplementation(async (op) => ({
    status: 200,
    headers: {},
    data:
      op === "listProviders"
        ? {
            items: [
              {
                id: "p",
                enabled: true,
                definition: {
                  name: "Local",
                  model_profiles: [{ name: "first" }, { name: "second" }],
                },
              },
            ],
          }
        : {
            task_id: "task",
            objective_id: "goal",
            model_effect: "pending_restart",
          },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({})}>
        <WorkItemExecutionSettings task={item} epoch="database" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByText("Current Run model")).toBeTruthy();
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "listProviders"),
  ).toHaveLength(0);
  fireEvent.click(
    screen.getByRole("button", { name: "Edit work-item settings" }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Execution model" }),
  );
  fireEvent.click(
    await screen.findByRole("option", { name: "second · Local" }),
  );
  fireEvent.click(
    screen.getByRole("checkbox", {
      name: "Stop the current Run and apply now",
    }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Save work-item settings" }),
  );
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "updateHyperTaskExecutionSettings",
      {
        path: { task_id: "task" },
        headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
        body: {
          database_epoch: "database",
          control_epoch: 2,
          objective_control_epoch: 3,
          expected_run_id: "original",
          model_ref: "p/second",
          apply_mode: "stop_then_restart",
        },
      },
    ),
  );
});
