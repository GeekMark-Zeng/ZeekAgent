// @vitest-environment jsdom
import { useState } from "react";
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ReactFlowProps } from "@xyflow/react";
import type { CanvasNode } from "../src/features/workflows/workflow-model";
const flow = vi.hoisted(() => ({ props: {} as ReactFlowProps<CanvasNode> }));
vi.mock("@xyflow/react", async () => ({
  ...(await vi.importActual<typeof import("@xyflow/react")>("@xyflow/react")),
  ReactFlow: (props: ReactFlowProps<CanvasNode>) => {
    flow.props = props;
    return null;
  },
}));
import { WorkflowCanvas } from "../src/features/workflows/WorkflowCanvas";
import { newDocument, newNode } from "../src/features/workflows/workflow-model";
import type { RecordValue } from "../src/state/records";
afterEach(cleanup);

function Editor({ onChange }: { onChange: (document: RecordValue) => void }) {
  const [document, setDocument] = useState(newDocument);
  return (
    <WorkflowCanvas
      document={document}
      selected="start"
      onSelect={() => {}}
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
  act(() => flow.props.onNodesChange!([{ type: "remove", id: "start" }]));
  expect(flow.props.nodes?.map((node) => node.id)).toEqual(["END"]);
  expect(flow.props.edges).toEqual([]);
  expect(onChange.mock.lastCall![0]).toMatchObject({
    nodes: {},
    edges: [],
    entry: "",
  });
});
