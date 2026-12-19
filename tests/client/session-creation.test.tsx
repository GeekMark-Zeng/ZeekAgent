// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import {
  ClientTestContext,
  clientContext as baseContext,
} from "./client-test-context";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { SessionFields } from "../../apps/studio/src/features/shared/SessionFields";

function clientContext(...args: Parameters<typeof baseContext>) {
  const context = baseContext(...args);
  context.api.set("getServiceSettings", {}, { version: 1 });
  context.api.set(
    "getWorkspaceConfiguration",
    { path: { workspace_id: "ws_alpha" } },
    { effective: {} },
  );
  return context;
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
it("uses the shared menu for configured models while preserving arbitrary model references", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set(
    "listProviders",
    {},
    {
      items: [
        {
          id: "provider_alpha",
          name: "Alpha",
          enabled: true,
          definition: { model_profiles: [{ name: "review-model" }] },
        },
      ],
    },
  );
  const change = vi.fn();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <SessionFields value={{}} onChange={change} onBusyChange={vi.fn()} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByText("Model", { selector: "summary" }));
  fireEvent.click(screen.getByRole("button", { name: "Configured models" }));
  fireEvent.click(screen.getByRole("option", { name: "review-model" }));
  expect(change).toHaveBeenLastCalledWith({
    model_ref: "provider_alpha/review-model",
  });
  fireEvent.change(screen.getByPlaceholderText("Use default model"), {
    target: { value: "custom/model" },
  });
  expect(change).toHaveBeenLastCalledWith({ model_ref: "custom/model" });
});
it("offers named workspaces and carries the selected folder into the new session", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    connected: false,
    selectedSessionId: "",
    workspaceId: "ws_alpha",
    dialog: { operation: "createSessionFromMessage" },
  });
  context.api.set(
    "listWorkspaces",
    {},
    {
      items: [
        {
          id: "ws_alpha",
          name: "Alpha project",
          root_path: "C:/Projects/Alpha",
        },
      ],
    },
  );
  context.api.set(
    "getWorkspace",
    { path: { workspace_id: "ws_alpha" } },
    { id: "ws_alpha", name: "Alpha project", root_path: "C:/Projects/Alpha" },
  );
  const mutate = vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 201,
    headers: {},
    data: {
      session: { id: "session_alpha" },
      run: { run_id: "run_alpha" },
      title_usage: { total_tokens: null },
    },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Workspace" }));
  expect(screen.getByRole("option", { name: "Alpha project" })).toBeTruthy();
  expect(
    screen
      .getByRole("option", { name: "Alpha project" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  fireEvent.keyDown(screen.getByRole("option", { name: "Alpha project" }), {
    key: "Escape",
  });
  expect(screen.queryByRole("textbox", { name: "Workspace id" })).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "First message" }), {
    target: { value: "Review this project" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start session" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "createSessionFromMessage",
      expect.objectContaining({
        body: {
          workspace_id: "ws_alpha",
          model_ref: null,
          permission_level: "workspace_full",
          reasoning_effort: null,
          input: {
            content_blocks: [{ type: "text", text: "Review this project" }],
          },
          execution_mode: "trusted_local",
        },
      }),
    ),
  );
  expect(context.selectSession).toHaveBeenCalledWith("session_alpha");
  expect(context.selectWorkspace).toHaveBeenCalledWith("ws_alpha");
  expect(context.closeDialog).toHaveBeenCalled();
});

it("allows a workspace-free isolated session with explicit model", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    connected: false,
    workspaceId: "ws_alpha",
    dialog: { operation: "createSessionFromMessage" },
  });
  const mutate = vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 201,
    headers: {},
    data: {
      session: { id: "session_free" },
      run: { run_id: "run_free" },
      title_usage: { total_tokens: null },
    },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Workspace" }));
  fireEvent.click(screen.getByRole("option", { name: "No workspace" }));
  fireEvent.click(
    screen.getByRole("button", { name: "Execution environment" }),
  );
  fireEvent.click(screen.getByRole("option", { name: "Isolated" }));
  expect(screen.queryByRole("textbox", { name: "Title" })).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "First message" }), {
    target: { value: "Inspect this module" },
  });
  fireEvent.click(screen.getByText("Model", { selector: "summary" }));
  fireEvent.change(screen.getByLabelText(/Model/), {
    target: { value: "provider_alpha/custom-model" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start session" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "createSessionFromMessage",
      expect.objectContaining({
        body: {
          workspace_id: null,
          execution_mode: "isolated",
          input: {
            content_blocks: [{ type: "text", text: "Inspect this module" }],
          },

          model_ref: "provider_alpha/custom-model",
          permission_level: "workspace_full",
          reasoning_effort: null,
        },
      }),
    ),
  );
  expect(context.selectWorkspace).toHaveBeenCalledWith("");
});

it("retries the advanced first-message form with the original body and identity", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    connected: false,
    dialog: { operation: "createSessionFromMessage" },
  });
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockRejectedValueOnce(new Error("Response not confirmed"))
    .mockResolvedValueOnce({
      status: 201,
      headers: {},
      data: {
        session: { id: "retried" },
        run: { run_id: "first" },
        title_usage: { total_tokens: null },
      },
    });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: "First message" }), {
    target: { value: "Inspect the project" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start session" }));
  await waitFor(() =>
    expect(screen.getByText("Response not confirmed")).toBeTruthy(),
  );
  expect(
    screen.getByRole("textbox", { name: "First message" }).closest("fieldset")
      ?.disabled,
  ).toBe(true);
  expect(context.selectSession).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Start session" }));
  await waitFor(() =>
    expect(context.selectSession).toHaveBeenCalledWith("retried"),
  );
  expect(mutate.mock.calls[1]).toEqual(mutate.mock.calls[0]);
});

it("allows correction of the advanced form after a validation rejection", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    connected: false,
    dialog: { operation: "createSessionFromMessage" },
  });
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockRejectedValueOnce(
      new ServiceError({
        code: "model_capability_unsupported",
        status: 422,
        retryable: false,
        message: "Choose a supported model",
      }),
    )
    .mockResolvedValueOnce({
      status: 201,
      headers: {},
      data: { session: { id: "corrected" }, run: { run_id: "first" } },
    });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: "First message" }), {
    target: { value: "Original task" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start session" }));
  await waitFor(() =>
    expect(screen.getByText("Choose a supported model")).toBeTruthy(),
  );
  const input = screen.getByRole("textbox", { name: "First message" });
  expect(input.closest("fieldset")?.disabled).toBe(false);
  fireEvent.change(input, { target: { value: "Corrected task" } });
  fireEvent.change(screen.getByLabelText(/^Model/), {
    target: { value: "provider/model" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start session" }));
  await waitFor(() =>
    expect(context.selectSession).toHaveBeenCalledWith("corrected"),
  );
  expect(mutate.mock.calls[1][1]?.requestId).not.toBe(
    mutate.mock.calls[0][1]?.requestId,
  );
  expect(mutate.mock.calls[1][1]?.body).toMatchObject({
    model_ref: "provider/model",
    input: { content_blocks: [{ type: "text", text: "Corrected task" }] },
  });
});
