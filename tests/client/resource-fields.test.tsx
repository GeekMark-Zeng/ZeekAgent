// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { SchemaFields } from "../../apps/studio/src/features/shared/SchemaFields";
import { schemas } from "../../packages/client-sdk/generated/schemas";
import { translate } from "../../packages/design-system/i18n";

afterEach(cleanup);
const t = (value: string) => translate(value, "zh-CN");

function Editor({ schema, initial }: { schema: unknown; initial: unknown }) {
  const [value, setValue] = useState(initial);
  return (
    <form>
      <SchemaFields schema={schema} value={value} onChange={setValue} />
      <output>{JSON.stringify(value)}</output>
    </form>
  );
}

const payload = () => JSON.parse(screen.getByRole("status").textContent!);
const box = (label: string) => screen.getByRole("textbox", { name: t(label) });
const select = (label: string, option: string) => {
  fireEvent.click(screen.getByRole("button", { name: t(label) }));
  fireEvent.click(screen.getByRole("option", { name: t(option) }));
};

it("accepts a server description immediately without populating other optional overrides", () => {
  const initial = {
    name: "ledger",
    connection: { transport: "stdio", command: "ledger", execution_mode: "trusted_local" },
    write_scope: { scope: "user" },
  };
  render(<Editor schema={schemas.McpServerCreate} initial={initial} />);
  fireEvent.change(box("Description"), { target: { value: "Local tools" } });
  expect(payload()).toEqual({ ...initial, description: "Local tools" });
});

it("enables typing a nullable model override directly into an agent definition", () => {
  const initial = { name: "review", type: "main", extends: "builtin" };
  render(<Editor schema={schemas.AgentDefinition} initial={initial} />);
  fireEvent.change(box("Model ref"), { target: { value: "local/reviewer" } });
  expect(payload()).toEqual({ ...initial, model_ref: "local/reviewer" });
});

it("marks agent instructions required only for standalone definitions", () => {
  render(<Editor schema={schemas.AgentDefinition} initial={{ name: "review", type: "main" }} />);
  expect(box("System prompt").getAttribute("aria-required")).toBe("true");
  select("Extends", "builtin");
  expect(box("System prompt").getAttribute("aria-required")).not.toBe("true");
  expect(payload()).toEqual({ name: "review", type: "main", extends: "builtin" });
});

it("removes the workspace identity from both the form and payload on return to user scope", () => {
  render(<Editor schema={schemas.WriteScope} initial={{ scope: "workspace", workspace_id: "ledger" }} />);
  select("Scope", "user");
  expect(payload()).toEqual({ scope: "user" });
  expect(screen.queryByText(t("Workspace id"), { exact: false })).toBeNull();
});

it("shows a single transport choice for a local MCP connection", () => {
  const initial = { transport: "stdio", command: "node", execution_mode: "trusted_local" };
  render(<Editor schema={schemas.McpConnectionConfig} initial={initial} />);
  expect(screen.queryByDisplayValue("stdio")).toBeNull();
  expect(box("Command")).toHaveProperty("value", "node");
});

it("shows network targets only when switching to isolated execution on a new server", () => {
  const initial = { transport: "stdio", command: "node", execution_mode: "trusted_local" };
  render(<Editor schema={schemas.StdioConnectionConfig} initial={initial} />);
  expect(screen.queryByText(t("Network targets"), { exact: false })).toBeNull();
  select("Execution mode", "isolated");
  expect(screen.getByText(t("Network targets"))).toBeTruthy();
});

it("keeps configured network targets visible for removal when switching to local execution", () => {
  const target = { host: "example.test", port: 443 };
  const initial = {
    name: "tools",
    connection: {
      transport: "stdio",
      command: "node",
      execution_mode: "isolated",
      network_targets: [target],
    },
    write_scope: { scope: "user" },
  };
  render(<Editor schema={schemas.McpServerCreate} initial={initial} />);
  select("Execution mode", "trusted_local");
  expect(box("Host")).toHaveProperty("value", target.host);
  expect(payload().connection.network_targets).toEqual([target]);
  fireEvent.click(screen.getByRole("button", { name: t("Remove item") }));
  expect(payload().connection.network_targets).toEqual([]);
});

it("does not send an empty argument when Enter moves focus to the next row", () => {
  const initial = { transport: "stdio", command: "node", execution_mode: "trusted_local" };
  render(<Editor schema={schemas.StdioConnectionConfig} initial={initial} />);
  fireEvent.change(box("Args"), { target: { value: "folder containing spaces" } });
  fireEvent.keyDown(box("Args"), { key: "Enter" });
  expect(document.activeElement).toBe(box(t("Args") + " 2"));
  expect(payload().args).toEqual(["folder containing spaces"]);
  fireEvent.change(document.activeElement!, { target: { value: "--verbose" } });
  expect(payload().args).toEqual(["folder containing spaces", "--verbose"]);
});

it("keeps a Chinese IME commit inside the current argument", () => {
  const initial = { transport: "stdio", command: "node", execution_mode: "trusted_local", args: ["one"] };
  render(<Editor schema={schemas.StdioConnectionConfig} initial={initial} />);
  fireEvent.keyDown(box("Args"), { key: "Enter", isComposing: true });
  expect(screen.queryByRole("textbox", { name: t("Args") + " 2" })).toBeNull();
  expect(payload()).toEqual(initial);
});
