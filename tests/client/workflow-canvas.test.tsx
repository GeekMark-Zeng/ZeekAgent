// @vitest-environment jsdom
import { useState } from "react";
import {
  act,
  cleanup,
  render,
  fireEvent,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ReactFlowProps } from "@xyflow/react";
import type { CanvasNode } from "../../apps/studio/src/features/workflows/workflow-model";
const flow = vi.hoisted(() => ({ props: {} as ReactFlowProps<CanvasNode> }));
vi.mock("@xyflow/react", async () => ({
  ...(await vi.importActual<typeof import("@xyflow/react")>("@xyflow/react")),
  ReactFlow: (props: ReactFlowProps<CanvasNode>) => {
    flow.props = props;
    return props.children;
  },
}));
vi.mock("../../apps/studio/src/preferences", () => ({
  usePreferences: () => ({ preferences: { language: "en" } }),
}));
import { WorkflowCanvas } from "../../apps/studio/src/features/workflows/WorkflowCanvas";
import { newDocument, newNode } from "../../apps/studio/src/features/workflows/workflow-model";
import type { RecordValue } from "../../packages/client-core/records";
afterEach(cleanup);

function Editor({
  onChange,
  initial = newDocument(),
}: {
  onChange: (document: RecordValue) => void;
  initial?: RecordValue;
}) {
  const [document, setDocument] = useState(initial);
  const [selected, onSelect] = useState("start");
  return (
    <WorkflowCanvas
      document={document}
      selected={selected}
      onSelect={onSelect}
      onChange={(next) => {
        setDocument(next);
        onChange(next);
      }}
    />
  );
}

it("keeps all measured nodes and edges throughout dragging without persisting canvas internals", () => {
  const onChange = vi.fn();
  render(<Editor onChange={onChange} />);
  act(() =>
    flow.props.onNodesChange!([
      {
        type: "dimensions",
        id: "start",
        dimensions: { width: 225, height: 104 },
      },
      {
        type: "dimensions",
        id: "END",
        dimensions: { width: 225, height: 104 },
      },
    ]),
  );
  expect(onChange).not.toHaveBeenCalled();
  for (const x of [100, 130, 160]) {
    act(() =>
      flow.props.onNodesChange!([
        {
          type: "position",
          id: "start",
          position: { x, y: 180 },
          dragging: true,
        },
      ]),
    );
    expect(flow.props.nodes?.map((node) => node.measured)).toEqual([
      { width: 225, height: 104 },
      { width: 225, height: 104 },
    ]);
    expect(flow.props.nodes?.find((node) => node.id === "start")).toMatchObject(
      { position: { x, y: 180 }, dragging: true },
    );
    expect(flow.props.edges).toHaveLength(1);
  }
  act(() =>
    flow.props.onNodesChange!([
      { type: "position", id: "start", dragging: false },
    ]),
  );
  expect(flow.props.nodes?.find((node) => node.id === "start")?.dragging).toBe(
    false,
  );
  const saved = onChange.mock.lastCall![0];
  expect(saved.display.studio.nodes.start).toEqual({ x: 160, y: 180 });
  expect(saved.nodes.start).toEqual(newNode("agent"));
  expect(JSON.stringify(saved)).not.toMatch(/measured|dragging/);
});

it("applies external document edits and debugger decorations while retaining node measurements", () => {
  const document = newDocument();
  const onChange = vi.fn();
  const { rerender } = render(
    <WorkflowCanvas
      document={document}
      selected="start"
      onSelect={() => {}}
      onChange={onChange}
    />,
  );
  act(() =>
    flow.props.onNodesChange!([
      {
        type: "dimensions",
        id: "start",
        dimensions: { width: 225, height: 104 },
      },
    ]),
  );
  rerender(
    <WorkflowCanvas
      document={{
        ...document,
        nodes: {
          start: { ...newNode("agent"), prompt: "Updated prompt" },
          review: newNode("approval"),
        },
      }}
      selected="review"
      onSelect={() => {}}
      onChange={onChange}
      statuses={{ start: "completed" }}
      breakpoints={[{ node_id: "review", graph_path: [] }]}
    />,
  );
  expect(flow.props.nodes?.map((node) => node.id)).toEqual([
    "start",
    "review",
    "END",
  ]);
  expect(flow.props.nodes?.[0]).toMatchObject({
    measured: { width: 225, height: 104 },
    data: { instruction: "Updated prompt", status: "completed" },
  });
  expect(flow.props.nodes?.[1]).toMatchObject({
    selected: true,
    data: { breakpoint: true },
  });
  expect(onChange).not.toHaveBeenCalled();
});

it("removes a selected node and its connected edges from both the canvas and workflow document", () => {
  const onChange = vi.fn();
  render(<Editor onChange={onChange} />);
  act(() =>
    flow.props.onDelete!({
      nodes: [flow.props.nodes![0]],
      edges: flow.props.edges!,
    }),
  );
  expect(flow.props.nodes?.map((node) => node.id)).toEqual(["END"]);
  expect(flow.props.edges).toEqual([]);
  expect(onChange.mock.lastCall![0]).toMatchObject({
    nodes: {},
    edges: [],
    entry: "",
  });
});

it("retains edge selection without saving it as workflow data", () => {
  const onChange = vi.fn();
  render(<Editor onChange={onChange} />);
  act(() =>
    flow.props.onEdgesChange!([
      { type: "select", id: "edge:0", selected: true },
    ]),
  );
  expect(flow.props.edges?.[0].selected).toBe(true);
  expect(flow.props.nodes?.every((node) => !node.selected)).toBe(true);
  expect(onChange).not.toHaveBeenCalled();
});

it("deletes only selected connections and clears selection when edge indices shift", () => {
  const initial = {
    ...newDocument(),
    nodes: { start: newNode("agent"), next: newNode("agent") },
    edges: [
      { from: "start", to: "END" },
      { from: "start", to: "next" },
    ],
  };
  const onChange = vi.fn();
  render(<Editor initial={initial} onChange={onChange} />);
  act(() =>
    flow.props.onEdgesChange!([
      { type: "select", id: "edge:0", selected: true },
    ]),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Delete selected connections" }),
  );
  expect(onChange.mock.lastCall![0]).toEqual({
    ...initial,
    edges: [{ from: "start", to: "next" }],
  });
  expect(flow.props.edges?.[0]).toMatchObject({
    source: "start",
    target: "next",
    selected: false,
  });
  expect(
    screen.queryByRole("button", { name: "Delete selected connections" }),
  ).toBeNull();
});

it("opens branch rules instead of deleting a derived route", () => {
  const onChange = vi.fn();
  render(
    <Editor
      initial={{
        ...newDocument(),
        nodes: { start: newNode("branch") },
        edges: [],
      }}
      onChange={onChange}
    />,
  );
  act(() =>
    flow.props.onEdgesChange!([
      { type: "select", id: "route:start:0", selected: true },
    ]),
  );
  expect(
    screen.queryByRole("button", { name: "Delete selected connections" }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Edit branch routing rules" }),
  );
  expect(flow.props.nodes?.find((node) => node.id === "start")?.selected).toBe(
    true,
  );
  expect(onChange).not.toHaveBeenCalled();
});

it("removes a node and its connections atomically when the canvas deletes both", () => {
  const onChange = vi.fn();
  render(<Editor onChange={onChange} />);
  const deleted = { nodes: [flow.props.nodes![0]], edges: flow.props.edges! };
  act(() => {
    flow.props.onNodesChange!([{ type: "remove", id: "start" }]);
    flow.props.onEdgesChange!([{ type: "remove", id: "edge:0" }]);
    flow.props.onDelete?.(deleted);
  });
  expect(onChange.mock.lastCall![0]).toMatchObject({
    nodes: {},
    edges: [],
    entry: "",
  });
  expect(onChange.mock.lastCall![0].nodes).toEqual({});
});
