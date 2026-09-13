import { useLayoutEffect, useMemo, useState } from "react";
import {
  applyNodeChanges,
  Background,
  Panel,
  useReactFlow,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Glyph, IconButton } from "../../ui";
import { Localized } from "../../i18n";
import { record, records, text, type RecordValue } from "../../state/records";
import {
  graphNodes,
  graphEdges,
  moveNodes,
  removeNode,
  nodeKinds,
  type CanvasNode,
  type NodeKind,
} from "./workflow-model";

function TaskNode({ data, selected }: NodeProps<CanvasNode>) {
  const kind = nodeKinds[data.kind as NodeKind];
  return (
    <Localized>
      <div
        className={`workflow-node ${selected ? "selected" : ""} ${data.status === "started" ? "running" : ""} ${data.status === "completed" ? "finished" : ""}`}
      >
        <Handle type="target" position={Position.Left} />
        <div className="workflow-node-kind">
          <Glyph name={kind?.icon || "check"} size={16} />
          {kind?.label || "Output"}
          {data.breakpoint && <span className="breakpoint-dot" />}
          {data.status && <span>{data.status}</span>}
        </div>
        <strong data-no-i18n={data.kind !== "end"}>{data.label}</strong>
        <p data-no-i18n={!!data.instruction && data.kind !== "end"}>
          {data.instruction || "Configure typed input and output"}
        </p>
        {data.kind !== "end" && (
          <Handle type="source" position={Position.Right} />
        )}
      </div>
    </Localized>
  );
}
const nodeTypes = { task: TaskNode };
const emptyStatuses: Record<string, string> = {};
const emptyBreakpoints: RecordValue[] = [];
export function WorkflowCanvas({
  document,
  onChange,
  selected,
  onSelect,
  statuses = emptyStatuses,
  breakpoints = emptyBreakpoints,
}: {
  document: RecordValue;
  onChange: (document: RecordValue) => void;
  selected: string;
  onSelect: (id: string) => void;
  statuses?: Record<string, string>;
  breakpoints?: RecordValue[];
}) {
  const sourceNodes = useMemo(() => graphNodes(document), [document]);
  const [nodes, setNodes] = useState(sourceNodes);
  // Document edits replace semantic data and positions, while the canvas keeps
  // its measured dimensions and drag state. Dropping measurements hides nodes
  // until React Flow can measure them again on the next animation frame.
  useLayoutEffect(() => {
    setNodes((current) => {
      const previous = new Map(current.map((node) => [node.id, node]));
      return sourceNodes.map((node) => ({ ...previous.get(node.id), ...node }));
    });
  }, [sourceNodes]);
  const decoratedNodes = useMemo(
    () =>
      nodes.map((node) => ({
        ...node,
        selected: node.id === selected,
        data: {
          ...node.data,
          status: statuses[node.id],
          breakpoint: breakpoints.some(
            (bp) =>
              bp.node_id === node.id &&
              Array.isArray(bp.graph_path) &&
              bp.graph_path.length === 0,
          ),
        },
      })),
    [nodes, selected, statuses, breakpoints],
  );
  const edges = useMemo(() => graphEdges(document), [document]);
  return (
    <ReactFlowProvider>
      <ReactFlow
        nodes={decoratedNodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={(changes) => {
          setNodes((current) => applyNodeChanges(changes, current));
          let next = document;
          for (const change of changes) {
            if (change.type === "position" && change.position)
              next = moveNodes(next, [
                { id: change.id, position: change.position },
              ]);
            if (change.type === "remove") next = removeNode(next, change.id);
          }
          if (next !== document) onChange(next);
        }}
        onEdgesChange={(changes) => {
          const deleted = new Set(
            changes
              .filter((change) => change.type === "remove")
              .map((change) => change.id),
          );
          if (deleted.size)
            onChange({
              ...document,
              edges: records(document.edges).filter(
                (_, index) => !deleted.has(`edge:${index}`),
              ),
            });
        }}
        onConnect={(connection) => {
          if (
            connection.source === "END" ||
            record(record(document.nodes)[connection.source]).type === "branch"
          )
            return;
          const edges = records(document.edges);
          if (
            !edges.some(
              (edge) =>
                edge.from === connection.source &&
                edge.to === connection.target,
            )
          )
            onChange({
              ...document,
              edges: [
                ...edges,
                { from: connection.source, to: connection.target },
              ],
            });
        }}
        onNodeClick={(_, node) => onSelect(node.id)}
        fitView
        fitViewOptions={{ padding: 0.17 }}
        minZoom={0.2}
        maxZoom={1.4}
        defaultEdgeOptions={{ type: "smoothstep" }}
        aria-label="Workflow canvas"
      >
        <Background gap={22} size={1} />
        <FlowControls />
      </ReactFlow>
    </ReactFlowProvider>
  );
}
function FlowControls() {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  return (
    <Panel position="bottom-left">
      <div className="flow-controls">
        <IconButton icon="plus" label="Zoom In" onClick={() => void zoomIn()} />
        <IconButton
          icon="minus"
          label="Zoom Out"
          onClick={() => void zoomOut()}
        />
        <IconButton
          icon="fit"
          label="Fit View"
          onClick={() => void fitView({ padding: 0.17 })}
        />
      </div>
    </Panel>
  );
}
