// @vitest-environment jsdom
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../../packages/client-core/records";

const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  uploadFile: vi.fn(),
  chooseDirectory: vi.fn(),
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
const available = {
  id: "ws",
  version: 1,
  name: "ZeekTest",
  root_path: "C:/ZeekTest",
};
const missing = {
  id: "missing",
  version: 1,
  name: "Missing project",
  root_path: "C:/Missing",
};
const response = (data: unknown) => ({ status: 200, headers: {}, data });
const calls = (operation: string) =>
  bridge.request.mock.calls.filter(([name]) => name === operation);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

async function setup(session: RecordValue = {}, run: RecordValue = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    selectedSessionId: String(session.id || ""),
    workspaceId: "",
  });
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "listWorkspaces")
      return response({ items: [available, missing] });
    if (operation === "getWorkspace") return response(available);
    if (operation === "createWorkspace")
      return response({
        id: "ws_new",
        version: 1,
        name: "New Project",
        root_path: options.body.root_path,
      });
    if (operation === "getWorkspaceAvailability")
      return response({
        workspace_id: options.path.workspace_id,
        status:
          options.path.workspace_id === "missing" ? "missing" : "available",
      });
    if (operation === "patchSession")
      return response({
        ...session,
        workspace_id: options.body.workspace_id,
        version: 2,
      });
    if (operation === "getServiceSettings") return response({ version: 1 });
    if (operation === "getWorkspaceConfiguration")
      return response({ effective: {} });
    return response({ items: [] });
  });
  function Harness() {
    const [draft, setDraft] = useState<RecordValue>({
      execution_mode: "trusted_local",
      ...session,
    });
    const [draftKey] = useState(() => crypto.randomUUID());
    return (
      <PreferencesProvider>
        <ClientTestContext value={context}>
          <Composer
            session={session.id ? session : draft}
            run={run}
            onRun={vi.fn()}
            draftKey={draftKey}
            onDraftChange={session.id ? undefined : setDraft}
          />
        </ClientTestContext>
      </PreferencesProvider>
    );
  }
  await act(async () => {
    render(<Harness />);
  });
  return context;
}

it("opens an accessible workspace selector when the projectless composer is clicked", async () => {
  await setup();
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  expect(input.readOnly).toBe(true);
  expect(input.placeholder).toBe("Select a workspace to start…");
  expect(
    screen.queryByRole("listbox", { name: "Select workspace" }),
  ).toBeNull();
  fireEvent.click(input);
  const choice = await screen.findByRole("option", { name: /ZeekTest/ });
  await waitFor(() =>
    expect((choice as HTMLButtonElement).disabled).toBe(false),
  );
  expect(
    (
      (await screen.findByRole("option", {
        name: /Missing project/,
      })) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  expect(screen.queryByRole("option", { name: "All workspaces" })).toBeNull();
  fireEvent.click(choice);
  await waitFor(() => expect(input.readOnly).toBe(false));
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  expect(calls("patchSession")).toHaveLength(0);
});

it("keeps a cancelled folder picker projectless without creating a session", async () => {
  bridge.chooseDirectory.mockResolvedValue(null);
  await setup();
  fireEvent.click(screen.getByRole("textbox", { name: "Message" }));
  fireEvent.click(await screen.findByRole("button", { name: "Open folder" }));
  await waitFor(() => expect(bridge.chooseDirectory).toHaveBeenCalledTimes(1));
  expect(calls("createWorkspace")).toHaveLength(0);
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .readOnly,
  ).toBe(true);
});

it("attaches the selected workspace to an idle existing projectless session", async () => {
  await setup({
    id: "greeting",
    version: 4,
    workspace_id: null,
    title: "Greeting",
  });
  fireEvent.click(screen.getByRole("textbox", { name: "Message" }));
  const choice = await screen.findByRole("option", { name: /ZeekTest/ });
  await waitFor(() =>
    expect((choice as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(choice);
  await waitFor(() => expect(calls("patchSession")).toHaveLength(1));
  expect(calls("patchSession")[0][1]).toMatchObject({
    path: { session_id: "greeting" },
    headers: { "If-Match": '"4"' },
    body: { workspace_id: "ws" },
  });
  expect(calls("createSessionFromMessage")).toHaveLength(0);
});

it("accepts the native folder result after the application loses focus to the chooser", async () => {
  let finish!: (value: string) => void;
  bridge.chooseDirectory.mockImplementation(
    () =>
      new Promise<string>((resolve) => {
        finish = resolve;
      }),
  );
  await setup();
  fireEvent.click(screen.getByRole("textbox", { name: "Message" }));
  fireEvent.click(await screen.findByRole("button", { name: "Open folder" }));
  await waitFor(() => expect(bridge.chooseDirectory).toHaveBeenCalledTimes(1));
  fireEvent.blur(window);
  await act(async () => {
    finish("C:/NewProject");
  });
  await waitFor(() => expect(calls("createWorkspace")).toHaveLength(1));
  expect(calls("createWorkspace")[0][1].body).toEqual({
    root_path: "C:/NewProject",
  });
  await waitFor(() =>
    expect(
      (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
        .readOnly,
    ).toBe(false),
  );
});

it("uses the assigned session workspace even when the sidebar shows all workspaces", async () => {
  await setup({ id: "existing", version: 1, workspace_id: "ws" });
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  expect(input.readOnly).toBe(false);
  fireEvent.click(input);
  expect(
    screen.queryByRole("listbox", { name: "Select workspace" }),
  ).toBeNull();
});

it("allows steering a legacy projectless run without rebinding its frozen workspace", async () => {
  await setup(
    { id: "running", version: 1, workspace_id: null },
    { id: "run", status: "running" },
  );
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  expect(input.readOnly).toBe(false);
  fireEvent.click(input);
  expect(
    screen.queryByRole("listbox", { name: "Select workspace" }),
  ).toBeNull();
  expect(calls("patchSession")).toHaveLength(0);
});
