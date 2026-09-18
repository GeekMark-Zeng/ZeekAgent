// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { ActionDialog } from "../src/features/shared/ActionDialog";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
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
  expect(
    (screen.getByRole("combobox", { name: "Workspace" }) as HTMLSelectElement)
      .value,
  ).toBe("ws_alpha");
  expect(screen.getByRole("option", { name: "Alpha project" })).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: "Workspace id" })).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "First message" }), {
    target: { value: "Review this project" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start conversation" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "createSessionFromMessage",
      expect.objectContaining({
        body: {
          workspace_id: "ws_alpha",
          model_ref: null,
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

it("allows a workspace-free isolated session with explicit agent and model", async () => {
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
  fireEvent.change(screen.getByRole("combobox", { name: "Workspace" }), {
    target: { value: "" },
  });
  fireEvent.change(screen.getByRole("combobox", { name: "Execution mode" }), {
    target: { value: "isolated" },
  });
  expect(screen.queryByRole("textbox", { name: "Title" })).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "First message" }), {
    target: { value: "Inspect this module" },
  });
  fireEvent.click(screen.getByText("Agent and model"));
  fireEvent.change(screen.getByLabelText(/Agent/), {
    target: { value: "architect" },
  });
  fireEvent.change(screen.getByLabelText(/Model/), {
    target: { value: "provider_alpha/custom-model" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start conversation" }));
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
          mode: "architect",
          model_ref: "provider_alpha/custom-model",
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
  fireEvent.click(screen.getByRole("button", { name: "Start conversation" }));
  await waitFor(() =>
    expect(screen.getByText("Response not confirmed")).toBeTruthy(),
  );
  expect(
    screen.getByRole("textbox", { name: "First message" }).closest("fieldset")
      ?.disabled,
  ).toBe(true);
  expect(context.selectSession).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Start conversation" }));
  await waitFor(() =>
    expect(context.selectSession).toHaveBeenCalledWith("retried"),
  );
  expect(mutate.mock.calls[1]).toEqual(mutate.mock.calls[0]);
});
