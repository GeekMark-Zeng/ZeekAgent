// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { SchemaFields } from "../src/features/shared/SchemaFields";
import { schemas } from "../src/contracts/schemas";
import { translate } from "../src/i18n";
afterEach(cleanup);
const t = (value: string) => translate(value, "zh-CN");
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
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: '"workspace"' },
  });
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
