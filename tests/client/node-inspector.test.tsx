// @vitest-environment jsdom
import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { NodeInspector } from "../../apps/studio/src/features/workflows/NodeInspector";
import { newNode } from "../../apps/studio/src/features/workflows/workflow-model";
import type { RecordValue } from "../../packages/client-core/records";
vi.mock("../../apps/studio/src/preferences", () => ({
  usePreferences: () => ({ preferences: { language: "en" } }),
}));
afterEach(cleanup);

function Editor({
  initial,
  onChange,
  onRename = () => {},
}: {
  initial: RecordValue;
  onChange: (node: RecordValue) => void;
  onRename?: (id: string) => void;
}) {
  const [node, setNode] = useState(initial);
  return (
    <NodeInspector
      id="start"
      node={node}
      isEntry
      onChange={(value) => {
        setNode(value);
        onChange(value);
      }}
      onSetEntry={() => {}}
      onRemove={() => {}}
      onRename={onRename}
    />
  );
}
it("edits common fields while preserving schemas, permissions, bindings and extension data", () => {
  const initial = {
    ...newNode("agent"),
    permission: { mode: "restricted" },
    bindings: { query: "/input/query" },
    extension: { preserved: true },
  };
  const onChange = vi.fn();
  render(<Editor initial={initial} onChange={onChange} />);
  fireEvent.change(screen.getByRole("textbox", { name: "Prompt" }), {
    target: { value: "Review the change" },
  });
  expect(onChange).toHaveBeenLastCalledWith({
    ...initial,
    prompt: "Review the change",
  });
  expect(
    screen.getAllByText("Data & bindings")[0].closest("details")?.open,
  ).toBe(false);
  expect(
    screen.getAllByText("Execution & safety")[0].closest("details")?.open,
  ).toBe(false);
});

it("lets the user rename the node explicitly with Enter", () => {
  const onRename = vi.fn();
  render(
    <Editor
      initial={newNode("agent")}
      onChange={() => {}}
      onRename={onRename}
    />,
  );
  const input = screen.getByRole("textbox", { name: "Node ID" });
  fireEvent.change(input, { target: { value: "review" } });
  expect(onRename).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onRename).toHaveBeenCalledWith("review");
});

it("shows rejected IDs and lets Escape cancel without changing the node", () => {
  const onRename = vi.fn(() => {
    throw new Error("A node with this ID already exists.");
  });
  render(
    <Editor
      initial={newNode("agent")}
      onChange={() => {}}
      onRename={onRename}
    />,
  );
  const input = screen.getByRole("textbox", {
    name: "Node ID",
  }) as HTMLInputElement;
  fireEvent.change(input, { target: { value: "existing" } });
  expect(input.checkValidity()).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Rename node" }));
  expect(screen.getByRole("alert").textContent).toBe(
    "A node with this ID already exists.",
  );
  expect(input.value).toBe("existing");
  fireEvent.keyDown(input, { key: "Escape" });
  expect(input.value).toBe("start");
  expect(input.checkValidity()).toBe(true);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(onRename).toHaveBeenCalledTimes(1);
});
it("updates data bindings without losing fields in other groups", () => {
  const initial = newNode("agent"),
    onChange = vi.fn();
  render(<Editor initial={initial} onChange={onChange} />);
  fireEvent.click(screen.getAllByText("Data & bindings")[0]);
  fireEvent.change(screen.getByLabelText("Bindings"), {
    target: { value: '{"query":"/input/query"}' },
  });
  expect(onChange).toHaveBeenLastCalledWith({
    ...initial,
    bindings: { query: "/input/query" },
  });
});
it("keeps complete node JSON available and returns to the grouped form", () => {
  const initial = newNode("branch"),
    onChange = vi.fn();
  render(<Editor initial={initial} onChange={onChange} />);
  fireEvent.click(screen.getByRole("button", { name: "Edit node JSON" }));
  const changed = { ...initial, default_to: "review" };
  fireEvent.change(screen.getByLabelText("Node JSON"), {
    target: { value: JSON.stringify(changed) },
  });
  expect(onChange).toHaveBeenLastCalledWith(changed);
  fireEvent.click(screen.getByRole("button", { name: "Use form" }));
  expect((screen.getByLabelText("Default to") as HTMLInputElement).value).toBe(
    "review",
  );
});
