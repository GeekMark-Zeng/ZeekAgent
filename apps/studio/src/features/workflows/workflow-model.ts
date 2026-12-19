import type { Node, Edge, XYPosition } from "@xyflow/react";
import {
  record,
  records,
  text,
  number,
  stableKey,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import type { IconName } from "../../../../../packages/design-system/ui";

export const nodeKinds = {
  agent: { label: "Agent", icon: "users", schema: "AgentNode" },
  branch: { label: "Branch", icon: "fork", schema: "BranchNode" },
  approval: { label: "Approval", icon: "shield", schema: "ApprovalNode" },
  mcp_tool: { label: "MCP tool", icon: "plug", schema: "McpToolNode" },
  subgraph: { label: "Subgraph", icon: "tree", schema: "SubgraphNode" },
} satisfies Record<string, { label: string; icon: IconName; schema: string }>;
export type NodeKind = keyof typeof nodeKinds;
export type CanvasNode = Node<{
  label: string;
  kind: string;
  instruction: string;
  status?: string;
  breakpoint?: boolean;
}>;
export const emptySchema = () => ({
  type: "object",
  properties: {},
  additionalProperties: false,
});
export function newNode(kind: NodeKind): RecordValue {
  const base = {
    type: kind,
    input_schema: emptySchema(),
    output_schema: emptySchema(),
    bindings: {},
  };
  switch (kind) {
    case "agent":
      return {
        ...base,
        agent_ref: "builtin:zeekagent",
        model_ref: null,
        tools: [],
        prompt: "",
      };
    case "branch":
      return {
        ...base,
        rules: [{ when: { "==": [1, 1] }, to: "END" }],
        default_to: "END",
      };
    case "approval":
      return {
        ...base,
        output_schema: {
          type: "object",
          properties: { approved: { type: "boolean" } },
          required: ["approved"],
          additionalProperties: false,
        },
        prompt: "Approve this step?",
        decision_field: "approved",
        on_reject: "terminate",
      };
    case "mcp_tool":
      return { ...base, server_ref: "", tool_name: "" };
    case "subgraph":
      return { ...base, workflow_ref: "", workflow_digest: "" };
  }
}
export function newDocument(): RecordValue {
  return {
    schema_version: "zeek.workflow/1",
    id: crypto.randomUUID(),
    version: "1.0.0",
    input_schema: emptySchema(),
    output_schema: emptySchema(),
    state_schema: emptySchema(),
    nodes: { start: newNode("agent") },
    edges: [{ from: "start", to: "END" }],
    entry: "start",
    output_bindings: {},
    display: { name: "Untitled workflow" },
  };
}
export function graphNodes(document: RecordValue): CanvasNode[] {
  const positions = record(record(record(document.display).studio).nodes);
  const nodes = Object.entries(record(document.nodes)).map(
    ([id, raw], index) => {
      const node = record(raw),
        display = record(positions[id]);
      return {
        id,
        type: "task",
        position: {
          x: number(display.x, 60 + (index % 3) * 290),
          y: number(display.y, 90 + Math.floor(index / 3) * 170),
        },
        data: {
          label: text(display.label, id),
          kind: text(node.type),
          instruction:
            text(node.prompt) ||
            text(node.tool_name) ||
            text(node.workflow_ref),
        },
      };
    },
  );
  const end = record(positions.END);
  return [
    ...nodes,
    {
      id: "END",
      type: "task",
      deletable: false,
      position: {
        x: number(end.x, 60 + (nodes.length % 3) * 290),
        y: number(end.y, 90 + Math.floor(nodes.length / 3) * 170),
      },
      data: { label: "End", kind: "end", instruction: "Workflow output" },
    },
  ];
}
export function graphEdges(document: RecordValue): Edge[] {
  const edges: Edge[] = records(document.edges).map((edge, index) => ({
    id: `edge:${index}`,
    source: text(edge.from),
    target: text(edge.to),
    type: "smoothstep",
  }));
  for (const [id, raw] of Object.entries(record(document.nodes))) {
    const node = record(raw);
    if (node.type !== "branch") continue;
    const routes = [
      ...records(node.rules).map((rule, index) => ({
        to: text(rule.to),
        label: `Rule ${index + 1}`,
      })),
      { to: text(node.default_to), label: "Default" },
    ];
    for (const [index, route] of routes.entries())
      if (route.to)
        edges.push({
          id: `route:${id}:${index}`,
          source: id,
          target: route.to,
          label: route.label,
          deletable: false,
          type: "smoothstep",
          style: { strokeDasharray: "5 4" },
        });
  }
  return edges;
}
export function moveNodes(
  document: RecordValue,
  changes: Array<{ id: string; position: XYPosition }>,
): RecordValue {
  const display = record(document.display),
    studio = record(display.studio),
    nodes = { ...record(studio.nodes) };
  for (const change of changes)
    nodes[change.id] = { ...record(nodes[change.id]), ...change.position };
  return { ...document, display: { ...display, studio: { ...studio, nodes } } };
}
export function removeNode(document: RecordValue, id: string): RecordValue {
  if (id === "END") return document;
  const nodes = Object.fromEntries(
    Object.entries(record(document.nodes))
      .filter(([key]) => key !== id)
      .map(([key, raw]) => {
        const node = record(raw);
        return [
          key,
          node.type === "branch"
            ? {
                ...node,
                rules: records(node.rules).filter((rule) => rule.to !== id),
                default_to: node.default_to === id ? "END" : node.default_to,
              }
            : node,
        ];
      }),
  );
  return {
    ...document,
    nodes,
    entry: document.entry === id ? Object.keys(nodes)[0] || "" : document.entry,
    edges: records(document.edges).filter(
      (edge) => edge.from !== id && edge.to !== id,
    ),
    ...(Array.isArray(document.loops)
      ? {
          loops: records(document.loops).filter(
            (loop) =>
              loop.entry !== id &&
              record(loop.back_edge).from !== id &&
              record(loop.back_edge).to !== id,
          ),
        }
      : {}),
  };
}
export function debugControl(
  run: RecordValue,
  state: RecordValue,
  allowWaiting = false,
): RecordValue {
  if (
    (run.status !== "paused" &&
      !(allowWaiting && run.status === "waiting_input")) ||
    run.checkpoint_sync !== "confirmed" ||
    !state.checkpoint_ref
  )
    throw new Error("Wait for a paused run with a confirmed checkpoint.");
  if (stableKey(run.checkpoint_ref) !== stableKey(state.checkpoint_ref))
    throw new Error(
      "The checkpoint changed. Refresh public state before continuing.",
    );
  return {
    expected_version: run.version,
    expected_generation: run.generation,
    checkpoint_ref: state.checkpoint_ref,
  };
}
