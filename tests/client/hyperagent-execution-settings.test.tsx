// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkItemExecutionSettings } from "../../apps/studio/src/features/hyperagent/WorkItemExecutionSettings";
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

it("keeps the selected read-only ceiling and Goal when reopening and sending a draft", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const bodies: unknown[] = [];
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "createHyperObjective") bodies.push(options.body);
    return { status: 200, headers: {}, data: op === "getHyperAgent" ? { database_epoch: "ceiling" } :
      op === "createHyperObjective" ? { conversation_id: "chat", turn_id: "turn" } : { items: [] } };
  });
  const page = () => <PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>;
  const first = render(page());
  const control = await screen.findByRole("button", { name: "Task settings" });
  fireEvent.click(control);
  fireEvent.click(await screen.findByRole("option", { name: "Workspace read-only" }));
  fireEvent.click(screen.getByText("Goal mode"));
  expect(screen.getByRole("switch", { name: "Goal mode" }).getAttribute("aria-checked")).toBe("true");
  const command = "For Shipping: grant workspace write access to record the boxes.";
  fireEvent.change(screen.getByRole("textbox", { name: "Message HyperAgent" }), { target: { value: command } });
  first.unmount();
  render(page());
  const editor = await screen.findByRole("textbox", { name: "Message HyperAgent" });
  expect((editor as HTMLTextAreaElement).value).toBe(command);
  fireEvent.click(screen.getByRole("button", { name: "Task settings" }));
  expect(screen.getByRole("switch", { name: "Goal mode" }).getAttribute("aria-checked")).toBe("true");
  fireEvent.keyDown(editor, { key: "Enter" });
  await waitFor(() => expect(bodies).toEqual([{
    database_epoch: "ceiling", text: command, interpretation: "conversation",
    execution_settings: { permission_level: "workspace_readonly", verification_strategy: "goal" },
  }]));
});

it("defaults independent tasks to workspace access and resets a wider explicit grant", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const bodies: Record<string, unknown>[] = [];
  const reply = (data: unknown) => ({ status: 200, headers: {}, data });
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "write-choice" });
    if (op === "createHyperObjective") {
      bodies.push(options.body);
      return reply({ objective_id: "saved", input_id: "source", input_revision: 1 });
    }
    return reply({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Task settings" }));
  const writeChoice = await screen.findByRole("option", { name: "Workspace access" });
  expect(writeChoice.getAttribute("aria-selected")).toBe("true");
  expect(writeChoice.textContent).toContain("Edit files and run commands in the workspace");
  fireEvent.click(screen.getByRole("option", { name: "Full access" }));
  const editor = screen.getByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor, { target: { value: "Fix Harbor stock." } });
  fireEvent.keyDown(editor, { key: "Enter" });
  await waitFor(() => expect(bodies).toEqual([{
    interpretation: "conversation", database_epoch: "write-choice", text: "Fix Harbor stock.",
    execution_settings: { permission_level: "full" },
  }]));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("getHyperObjective", expect.objectContaining({
    path: { objective_id: "saved" },
  })));
  fireEvent.click(await screen.findByRole("button", { name: "Task settings" }));
  expect((await screen.findByRole("option", { name: "Workspace access" }))
    .getAttribute("aria-selected")).toBe("true");
});

it("shows localized save and cancel controls when editing a blocked work item", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [] } });
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({})}>
        <WorkItemExecutionSettings
          task={{ ...item, state: "dispatch_blocked", run_id: null }}
          epoch="database"
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "\u7f16\u8f91\u5de5\u5355\u914d\u7f6e" }));
  expect(await screen.findByRole("button", { name: "\u4fdd\u5b58\u5de5\u5355\u914d\u7f6e" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "\u53d6\u6d88" }));
  expect(screen.getByRole("button", { name: "\u7f16\u8f91\u5de5\u5355\u914d\u7f6e" })).toBeTruthy();
});

it("keeps an ambiguous receiver instruction editable without offering to send the same request again", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const message = "Choose one explicit setting for the addressed work item.";
  bridge.request.mockImplementation(async (op) => {
    if (op === "createHyperObjective") throw Error(message);
    return { status: 200, headers: {}, data: op === "getHyperAgent" ? { database_epoch: "review" } : { items: [] } };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  const editor = await screen.findByRole("textbox", { name: "Message HyperAgent" });
  const instruction = "For Shipping: use model first/a or first/b.";
  fireEvent.change(editor, { target: { value: instruction } });
  fireEvent.keyDown(editor, { key: "Enter" });
  expect(await screen.findByText(message)).toBeTruthy();
  expect((editor as HTMLTextAreaElement).value).toBe(instruction);
  expect(screen.queryByRole("button", { name: "Retry submission" })).toBeNull();
});

it("shows the session's effective permission and changes only the model", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (op) => ({
    status: 200,
    headers: {},
    data: op === "listProviders" ? { items: [{
      id: "p", enabled: true, definition: { name: "Local", model_profiles: [{ name: "second" }] },
    }] } : {},
  }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <WorkItemExecutionSettings
      task={{ ...item, run_id: null, permission_ceiling: "workspace_readonly" }}
      epoch="database"
    />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Edit work-item settings" }));
  expect(screen.getByRole("button", { name: "Work-item permission" }).textContent).toBe("Workspace read-only");
  fireEvent.click(screen.getByRole("button", { name: "Execution model" }));
  fireEvent.click(await screen.findByRole("option", { name: "second · Local" }));
  fireEvent.click(screen.getByRole("button", { name: "Save work-item settings" }));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("updateHyperTaskExecutionSettings", {
    path: { task_id: "task" },
    headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
    body: { database_epoch: "database", control_epoch: 2, objective_control_epoch: 3,
      expected_run_id: null, model_ref: "p/second" },
  }));
});

it("allows confirming an inherited model for one held recipient at its existing permission", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [] } });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <WorkItemExecutionSettings
      task={{ ...item, run_id: null, dispatch_reason: "receiver_settings_unclear", state: "dispatch_blocked",
        permission_ceiling: "workspace_readonly", requested_settings: { permission_level: "workspace_readonly" } }}
      epoch="database"
    />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Edit work-item settings" }));
  fireEvent.click(await screen.findByRole("button", { name: "Confirm work-item settings" }));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("updateHyperTaskExecutionSettings", {
    path: { task_id: "task" }, headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
    body: { database_epoch: "database", control_epoch: 2, objective_control_epoch: 3,
      expected_run_id: null, model_ref: null },
  }));
});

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

it("previews a HyperAgent draft locally and submits only its Markdown source on Send", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const bodies: unknown[] = [];
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "createHyperObjective") bodies.push(options.body);
    return { status: 200, headers: {}, data: op === "getHyperAgent" ? { database_epoch: "preview" } :
      op === "createHyperObjective" ? { conversation_id: "chat", turn_id: "turn" } : { items: [] } };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  const input = await screen.findByRole("textbox", { name: "Message HyperAgent" });
  const source = "**Review** [API](https://example.org) ![Receipt](https://example.org/a)\n\n" +
    "~~~js\nconst id = 42;\n~~~\n\n<img src=x onerror=alert(1)>";
  fireEvent.change(input, { target: { value: source } });
  fireEvent.click(screen.getByRole("button", { name: "Preview Markdown" }));
  const preview = screen.getByRole("region", { name: "Markdown preview" });
  expect(preview.querySelector("strong")?.textContent).toBe("Review");
  expect(preview.querySelector("code .hljs-keyword")?.textContent).toBe("const");
  expect(preview.querySelector("a, img, script")).toBeNull();
  expect(preview.textContent).toContain("Receipt");
  fireEvent.click(screen.getByRole("button", { name: "Edit draft" }));
  expect(document.activeElement).toBe(input);
  expect(bodies).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Preview Markdown" }));
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(bodies).toEqual([expect.objectContaining({ text: source })]));
  expect(screen.queryByRole("region", { name: "Markdown preview" })).toBeNull();
});
