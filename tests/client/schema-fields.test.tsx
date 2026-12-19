// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { SchemaFields } from "../../apps/studio/src/features/shared/SchemaFields";
import { schemas } from "../../packages/client-sdk/generated/schemas";
import { translate } from "../../packages/design-system/i18n";
afterEach(cleanup);
const t = (value: string) => translate(value, "zh-CN");
it("preserves the credential kind and workspace when switching from environment to keyring", () => {
  const change = vi.fn();
  const write_scope = { scope: "workspace", workspace_id: "ledger" };
  render(
    <SchemaFields
      schema={schemas.CredentialCreate}
      label="Credential source"
      value={{ source: "env", kind: "provider_api_key", write_scope, env_var: "LEDGER_API_KEY" }}
      onChange={change}
      sensitive
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: t("Credential source") }));
  fireEvent.click(screen.getByRole("option", { name: t("system_keyring") }));
  expect(change).toHaveBeenCalledWith({ source: "system_keyring", kind: "provider_api_key", write_scope, secret: "" });
});
it("supports themed nested setting choices while preserving enum value types", () => {
  const change = vi.fn();
  render(
    <SchemaFields
      schema={{
        type: "object",
        properties: { level: { type: "integer", enum: [1, 2] } },
        required: ["level"],
      }}
      value={{ level: 1 }}
      onChange={change}
    />,
  );
  expect(screen.queryByRole("combobox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Level" }));
  fireEvent.click(screen.getByRole("option", { name: "2" }));
  expect(change).toHaveBeenCalledWith({ level: 2 });
});
it("names connection variants by their transport and preserves the selected payload", () => {
  function Editor() {
    const [value, setValue] = useState<unknown>({
      transport: "stdio",
      command: "node",
    });
    return (
      <>
        <SchemaFields
          schema={{
            oneOf: [
              {
                type: "object",
                properties: {
                  transport: { const: "stdio" },
                  command: { type: "string" },
                },
                required: ["transport", "command"],
              },
              {
                type: "object",
                properties: {
                  transport: {
                    type: "string",
                    enum: ["streamable_http", "sse"],
                  },
                  url: { type: "string" },
                },
                required: ["transport", "url"],
              },
            ],
            discriminator: { propertyName: "transport" },
          }}
          value={value}
          onChange={setValue}
          label="Connection"
        />
        <output>{JSON.stringify(value)}</output>
      </>
    );
  }
  render(<Editor />);
  fireEvent.click(screen.getByRole("button", { name: t("Connection") }));
  expect(screen.getByRole("option", { name: "stdio" })).toBeTruthy();
  expect(
    screen.getByRole("option", { name: "streamable_http / sse" }),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("option", { name: "streamable_http / sse" }),
  );
  expect(JSON.parse(screen.getByRole("status").textContent!)).toEqual({
    transport: "streamable_http",
    url: "",
  });
});
it("opens a saved HTTP MCP connection in the matching transport form", () => {
  const onChange = vi.fn();
  render(
    <SchemaFields
      schema={schemas.McpConnectionConfig}
      value={{
        transport: "streamable_http",
        url: "https://tools.example/mcp",
        auth: { type: "none" },
      }}
      onChange={onChange}
      label="Connection"
    />,
  );
  expect(screen.getByRole("textbox", { name: t("Url") })).toHaveProperty(
    "value",
    "https://tools.example/mcp",
  );
  expect(screen.queryByRole("textbox", { name: t("Command") })).toBeNull();
  expect(onChange).not.toHaveBeenCalled();
});
it("supports explicit null without confusing it with an omitted patch field", () => {
  function Editor() {
    const [value, setValue] = useState<unknown>(null);
    return (
      <>
        <SchemaFields
          schema={{ anyOf: [{ type: "string" }, { type: "null" }] }}
          value={value}
          onChange={setValue}
          label="Model reference"
        />
        <output>{JSON.stringify(value)}</output>
      </>
    );
  }
  render(<Editor />);
  expect(screen.getByRole("status").textContent).toBe("null");
  fireEvent.click(screen.getByRole("button", { name: t("Set value") }));
  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "p/model" },
  });
  expect(screen.getByRole("status").textContent).toBe('"p/model"');
  fireEvent.click(screen.getByRole("button", { name: t("Set to none") }));
  expect(screen.getByRole("status").textContent).toBe("null");
});
it("reveals the workspace identity when a conditional write scope requires it", () => {
  function Editor() {
    const [value, setValue] = useState<unknown>({ scope: "user" });
    return (
      <SchemaFields
        schema={schemas.WriteScope}
        value={value}
        onChange={setValue}
      />
    );
  }
  render(<Editor />);
  fireEvent.click(screen.getByRole("button", { name: t("Scope") }));
  fireEvent.click(screen.getByRole("option", { name: t("workspace") }));
  expect(screen.getByRole("textbox", { name: t("Workspace id") })).toBeTruthy();
});
it("marks invalid JSON so containing forms can block stale-value submission", () => {
  render(
    <SchemaFields
      schema={{ type: "object", additionalProperties: true }}
      value={{ action: "accept" }}
      onChange={() => {}}
      label="Structured answer"
    />,
  );
  const editor = screen.getByRole("textbox") as HTMLTextAreaElement;
  fireEvent.change(editor, { target: { value: '{"action":' } });
  expect(editor.checkValidity()).toBe(false);
});
it("updates the JSON editor when an external selection replaces its value", () => {
  const view = render(
    <SchemaFields
      schema={{ type: "object", additionalProperties: true }}
      value={{ source: "first" }}
      onChange={() => {}}
      label="Source"
    />,
  );
  view.rerender(
    <SchemaFields
      schema={{ type: "object", additionalProperties: true }}
      value={{ source: "selected" }}
      onChange={() => {}}
      label="Source"
    />,
  );
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toContain(
    '"selected"',
  );
});
it("keeps an incomplete JSON draft when a parent renders the same committed value", () => {
  const value = { source: "first" };
  const view = render(
    <SchemaFields
      schema={{ type: "object" }}
      value={value}
      onChange={() => {}}
      label="Source"
    />,
  );
  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: '{"source":' },
  });
  view.rerender(
    <SchemaFields
      schema={{ type: "object" }}
      value={value}
      onChange={() => {}}
      label="Source"
    />,
  );
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe(
    '{"source":',
  );
});
it("preserves multiline agent instructions in an editable text area", () => {
  render(
    <SchemaFields
      schema={{ type: "string" }}
      value={"First instruction\nSecond instruction"}
      onChange={() => {}}
      label="System prompt"
    />,
  );
  const editor = screen.getByRole("textbox") as HTMLTextAreaElement;
  expect(editor.tagName).toBe("TEXTAREA");
  expect(editor.value).toBe("First instruction\nSecond instruction");
});

it("highlights editable JSON without executing markup or committing invalid drafts", () => {
  const onChange = vi.fn();
  const { container } = render(
    <SchemaFields
      schema={{ type: "object" }}
      value={{ count: 4, enabled: true, html: "<img src=x onerror=alert(1)>" }}
      onChange={onChange}
      label="Node JSON"
    />,
  );
  const input = screen.getByRole("textbox") as HTMLTextAreaElement;
  expect(container.querySelector(".hljs-number")?.textContent).toBe("4");
  expect(container.querySelector(".hljs-literal")?.textContent).toBe("true");
  expect(container.querySelector("pre img")).toBeNull();
  expect(container.querySelector("pre")?.getAttribute("aria-hidden")).toBe(
    "true",
  );
  fireEvent.change(input, { target: { value: '{"count":' } });
  expect(input.value).toBe('{"count":');
  expect(input.checkValidity()).toBe(false);
  expect(onChange).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: '{"count": 8}' } });
  expect(onChange).toHaveBeenLastCalledWith({ count: 8 });
  expect(container.querySelector(".hljs-number")?.textContent).toBe("8");
  expect(input.checkValidity()).toBe(true);
});
