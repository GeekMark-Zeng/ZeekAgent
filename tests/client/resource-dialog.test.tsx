// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { type ClientContext } from "../../apps/studio/src/state/client-context";
import { clientContext, ClientTestContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

function open(dialog: NonNullable<ClientContext["dialog"]>) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext({ connected: false, dialog });
  const mutate = vi.spyOn(context.api, "mutate").mockImplementation(() => new Promise(() => {}));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { mutate, api: context.api, close: context.closeDialog };
}
const button = (name: string) => screen.getByRole("button", { name });
const field = (name: string) => screen.getByRole("textbox", { name }) as HTMLInputElement;
const change = (name: string, value: string) => fireEvent.change(field(name), { target: { value } });
const choose = (label: string, name: string) => {
  fireEvent.click(button(label));
  fireEvent.click(screen.getByRole("option", { name }));
};

it("keeps connection choices in the modal focus scope even with desktop popups available", () => {
  const configure = vi.fn(() => new Promise(() => {}));
  vi.stubGlobal("zeekDesktop", {
    menus: {
      configure,
      onClosed: () => () => {},
      close: async () => {},
    },
  });
  open({ operation: "createMcpServer" });
  fireEvent.click(button("Transport"));
  expect(configure).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("option", { name: "Streamable HTTP" }));
  expect(field("Url")).toBeTruthy();
});

it("consumes Escape on the parent trigger before it can dismiss a form with open suggestions", () => {
  const { close } = open({ operation: "createAgent" });
  const trigger = button("Tools in use");
  fireEvent.click(trigger);
  expect(screen.getByRole("listbox")).toBeTruthy();
  fireEvent.keyDown(trigger, { key: "Escape" });
  expect(close).not.toHaveBeenCalled();
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("points to an invalid resource field in the visible form instead of leaving an unseen API message at the bottom", () => {
  const { mutate } = open({ operation: "createAgent" });
  change("Description", "Review a change");
  change("System prompt", "Review the change before commenting.");
  fireEvent.click(button("Create agent"));
  expect(document.activeElement).toBe(field("Name"));
  expect(field("Name").getAttribute("aria-invalid")).toBe("true");
  expect(mutate).not.toHaveBeenCalled();
});

it("submits a new agent from visible controls and leaves unedited defaults out of the request", () => {
  const { mutate } = open({ operation: "createAgent" });
  change("Name", "review");
  change("Description", "Review a change");
  change("System prompt", "Check the tests.");
  change("Tools", "read_file");
  fireEvent.click(button("Create agent"));
  expect(mutate.mock.calls[0]?.[1]?.body).toEqual({
    definition: {
      type: "main",
      name: "review",
      description: "Review a change",
      system_prompt: "Check the tests.",
      tools: ["read_file"],
    },
    write_scope: { scope: "user" },
  });
});

it("only offers built-in main agent names for inherited definitions and leaves overrides absent", () => {
  const { api, mutate } = open({ operation: "createAgent" });
  act(() => {
    api.set(
      "listAgents",
      {},
      {
        items: [
          { definition: { name: "base", type: "main" }, source: { scope: "builtin" } },
          { definition: { name: "custom", type: "main" }, source: { scope: "user" } },
          { definition: { name: "sub", type: "sub" }, source: { scope: "builtin" } },
        ],
      },
    );
  });
  choose("Extends", "builtin");
  expect(field("Name").placeholder).toBe("Choose or enter a built-in agent name");
  fireEvent.click(button("Choose a built-in agent"));
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.click(screen.getByRole("option", { name: "base" }));
  fireEvent.click(button("Create agent"));
  expect(mutate.mock.calls[0]?.[1]?.body).toEqual({
    definition: { name: "base", extends: "builtin", type: "main" },
    write_scope: { scope: "user" },
  });
});

it("distinguishes inherited task delegation from an explicitly disabled policy", () => {
  open({ operation: "createAgent" });
  choose("Extends", "builtin");
  expect(button("Delegation").textContent).toContain("Inherited");
  choose("Delegation", "Disabled");
  fireEvent.click(button("Edit JSON"));
  expect(JSON.parse(field("Configuration").value).definition.delegation).toEqual({ enabled: false });
});

it("keeps the unavailable built-in base out of standalone subagent settings", () => {
  open({ operation: "createAgent" });
  choose("Type", "Subagent");
  expect(screen.queryByRole("button", { name: "Extends" })).toBeNull();
  expect(field("System prompt").getAttribute("aria-required")).toBe("true");
});

it("gives a disabled server's switch the same neutral label as its visible caption", () => {
  open({ operation: "createMcpServer" });
  expect(screen.getByRole("switch", { name: "Activation" }).getAttribute("aria-checked")).toBe("false");
});

it("keeps duplicate map keys editable without submitting a silently overwritten value", () => {
  const { mutate } = open({ operation: "createMcpServer" });
  change("Name", "tools");
  change("Command", "node");
  change("Env 1 Key", "LOG");
  change("Env 1 Value", "$LOG");
  const list = field("Env 1 Key").closest(".schema-entries") as HTMLElement;
  fireEvent.click(within(list).getByRole("button", { name: "Add item" }));
  change("Env 2 Key", "LOG");
  change("Env 2 Value", "$LEVEL");
  fireEvent.click(button("Add server"));
  expect(mutate).not.toHaveBeenCalled();
  expect(field("Env 2 Key").checkValidity()).toBe(false);
  change("Env 2 Key", "LEVEL");
  fireEvent.click(button("Add server"));
  expect(mutate.mock.calls[0]?.[1]?.body).toMatchObject({
    connection: { env: { LOG: "$LOG", LEVEL: "$LEVEL" } },
  });
});

it("does not accept raw credentials from the MCP environment reference inputs", () => {
  const { mutate } = open({ operation: "createMcpServer" });
  change("Name", "tools");
  change("Command", "node");
  change("Env 1 Key", "KEY");
  change("Env 1 Value", "not-a-reference");
  fireEvent.click(button("Add server"));
  expect(field("Env 1 Value").checkValidity()).toBe(false);
  expect(mutate).not.toHaveBeenCalled();
  change("Env 1 Value", "$KEY");
  fireEvent.click(button("Add server"));
  expect(mutate.mock.calls[0]?.[1]?.body).toMatchObject({ connection: { env: { KEY: "$KEY" } } });
});

it("retains address and authentication between HTTP transports and excludes local process fields", () => {
  const { mutate } = open({ operation: "createMcpServer" });
  change("Name", "tools");
  change("Command", "node");
  choose("Transport", "Streamable HTTP");
  change("Url", "https://example.test/tools");
  choose("Auth", "Bearer");
  change("Credential ref", "credential_local");
  choose("Transport", "SSE");
  fireEvent.click(button("Add server"));
  expect(mutate.mock.calls[0]?.[1]?.body).toEqual({
    name: "tools",
    write_scope: { scope: "user" },
    connection: {
      transport: "sse",
      url: "https://example.test/tools",
      auth: { type: "bearer", credential_ref: "credential_local" },
    },
  });
});

it("keeps a broken JSON draft visible when switching back to the form would lose it", () => {
  const { mutate } = open({ operation: "createAgent" });
  fireEvent.click(button("Edit JSON"));
  change("Configuration", '{"definition":');
  fireEvent.click(button("Use form"));
  expect(field("Configuration").value).toBe('{"definition":');
  fireEvent.click(button("Create agent"));
  expect(mutate).not.toHaveBeenCalled();
});

it("keeps OAuth token values out of raw editors and readable text fields", () => {
  open({ operation: "createCredential" });
  choose("Secret format", "OAuth tokens");
  expect(screen.queryByRole("button", { name: "Edit JSON" })).toBeNull();
  expect(screen.getByLabelText("Access token").getAttribute("type")).toBe("password");
  expect(screen.getByLabelText("Refresh token").getAttribute("type")).toBe("password");
});

it("offers the chosen workspace's skill references without copying descriptions into the definition", () => {
  const { api } = open({
    operation: "createAgent",
    initial: {
      definition: { name: "test", type: "main" },
      write_scope: { scope: "workspace", workspace_id: "w1" },
    },
  });
  act(() => {
    for (const id of ["w1", "w2"]) {
      api.set(
        "listSkills",
        { query: { workspace_id: id } },
        {
          items: [
            {
              enabled: true,
              id,
              definition: { name: id + " review" },
              source: { qualified_name: id + ":review" },
            },
          ],
        },
      );
    }
  });
  fireEvent.click(button("Choose a skill"));
  expect(screen.queryByText("w2 review")).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: /w1 review/ }));
  expect(field("Skills").value).toBe("w1:review");
});

it("suggests concrete tools from agents with the same role without suggesting wildcard access", () => {
  const { api } = open({ operation: "createAgent" });
  act(() => {
    api.set(
      "listAgents",
      {},
      {
        items: [
          { enabled: true, definition: { type: "main" }, effective_tools: ["*", "read_file"] },
          { enabled: true, definition: { type: "sub" }, effective_tools: ["unrelated"] },
        ],
      },
    );
  });
  fireEvent.click(button("Tools in use"));
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.click(screen.getByRole("option", { name: "read_file" }));
  expect(field("Tools").value).toBe("read_file");
});
