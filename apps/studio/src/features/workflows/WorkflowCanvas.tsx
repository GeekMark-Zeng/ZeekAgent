import { useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import {
  applyNodeChanges,
  Background,
  Panel,
  useReactFlow,
  useStore,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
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
  const classes = ["workflow-node"];
  if (selected) classes.push("selected");
  if (data.status === "started") classes.push("running");
  if (data.status === "completed") classes.push("finished");
  return (
    <Localized>
      <div data-kind={data.kind} className={classes.join(" ")}>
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
const fitOptions = { padding: 0.17 };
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
  const autoFit = useRef(true);
  const sourceNodes = useMemo(() => graphNodes(document), [document]);
  const [nodes, setNodes] = useState(sourceNodes);
  const [edgeSelection, setEdgeSelection] = useState<Record<string, string>>(
    {},
  );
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
        selected: node.id === selected && !Object.keys(edgeSelection).length,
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
    [nodes, selected, statuses, breakpoints, edgeSelection],
  );
  const edges = useMemo(
    () =>
      graphEdges(document).map((edge) => ({
        ...edge,
        selected:
          edgeSelection[edge.id] ===
          JSON.stringify([edge.source, edge.target, edge.label]),
      })),
    [document, edgeSelection],
  );
  const selectedEdges = edges.filter((edge) => edge.selected);
  const deleteEdges = (ids: Set<string>) => {
    const removable = new Set(
      edges
        .filter((edge) => ids.has(edge.id) && edge.deletable !== false)
        .map((edge) => edge.id),
    );
    if (!removable.size) return;
    setEdgeSelection({});
    onChange({
      ...document,
      edges: records(document.edges).filter(
        (_, index) => !removable.has(`edge:${index}`),
      ),
    });
  };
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
          }
          if (next !== document) onChange(next);
        }}
        onEdgesChange={(changes) => {
          setEdgeSelection((current) => {
            const next = { ...current };
            for (const change of changes) {
              if (change.type !== "select") continue;
              const edge = edges.find((edge) => edge.id === change.id);
              if (change.selected && edge)
                next[edge.id] = JSON.stringify([
                  edge.source,
                  edge.target,
                  edge.label,
                ]);
              else delete next[change.id];
            }
            return next;
          });
          if (
            changes.some(
              (change) => change.type === "select" && change.selected,
            )
          )
            onSelect("");
        }}
        onDelete={({ nodes: deletedNodes, edges: deletedEdges }) => {
          // React Flow reports node and edge removals separately. Persist one
          // combined edit so an edge callback cannot restore a deleted node.
          const ids = new Set(
            deletedEdges
              .filter((edge) => edge.deletable !== false)
              .map((edge) => edge.id),
          );
          let next = {
            ...document,
            edges: records(document.edges).filter(
              (_, index) => !ids.has(`edge:${index}`),
            ),
          };
          for (const node of deletedNodes)
            next = removeNode(next, node.id) as typeof next;
          setEdgeSelection({});
          if (deletedNodes.some((node) => node.id === selected)) onSelect("");
          onChange(next);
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
        onNodeClick={(_, node) => {
          setEdgeSelection({});
          onSelect(node.id);
        }}
        onPaneClick={() => {
          setEdgeSelection({});
          onSelect("");
        }}
        deleteKeyCode={["Backspace", "Delete"]}
        fitView
        fitViewOptions={fitOptions}
        onMoveStart={(event) => {
          if (event) autoFit.current = false;
        }}
        onNodeDragStart={() => {
          autoFit.current = false;
        }}
        minZoom={0.2}
        maxZoom={1.4}
        defaultEdgeOptions={{ type: "smoothstep", interactionWidth: 24 }}
        aria-label="Workflow canvas"
      >
        <Background gap={22} size={1} />
        <FlowControls autoFit={autoFit} />
        {!!selectedEdges.length && (
          <Panel position="top-center">
            <Localized>
              <div className="flow-edge-actions">
                <Glyph name="graph" size={16} />
                <span>
                  {selectedEdges.length} <span>connections selected</span>
                </span>
                {selectedEdges.some((edge) => edge.deletable !== false) ? (
                  <>
                    <kbd data-no-i18n>Del</kbd>
                    <IconButton
                      icon="trash"
                      label="Delete selected connections"
                      onClick={() =>
                        deleteEdges(
                          new Set(selectedEdges.map((edge) => edge.id)),
                        )
                      }
                    />
                  </>
                ) : (
                  <IconButton
                    icon="edit"
                    label="Edit branch routing rules"
                    onClick={() => {
                      onSelect(selectedEdges[0].source);
                      setEdgeSelection({});
                    }}
                  />
                )}
              </div>
            </Localized>
          </Panel>
        )}
      </ReactFlow>
    </ReactFlowProvider>
  );
}
function FlowControls({ autoFit }: { autoFit: RefObject<boolean> }) {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  const width = useStore((state) => state.width);
  const height = useStore((state) => state.height);
  const previousSize = useRef({ width, height });

  // React Flow fits the initial graph. Follow subsequent pane resizes only
  // while the reader has left the viewport in automatic mode.
  useEffect(() => {
    const previous = previousSize.current;
    previousSize.current = { width, height };
    if (!autoFit.current || !width || !height || !previous.width || !previous.height) return;
    if (previous.width !== width || previous.height !== height) void fitView(fitOptions);
  }, [autoFit, fitView, height, width]);

  function zoom(direction: "in" | "out") {
    autoFit.current = false;
    if (direction === "in") void zoomIn();
    else void zoomOut();
  }

  return (
    <Panel position="bottom-left">
      <div className="flow-controls">
        <IconButton icon="plus" label="Zoom In" onClick={() => zoom("in")} />
        <IconButton
          icon="minus"
          label="Zoom Out"
          onClick={() => zoom("out")}
        />
        <IconButton
          icon="fit"
          label="Fit View"
          onClick={() => {
            autoFit.current = true;
            void fitView(fitOptions);
          }}
        />
      </div>
    </Panel>
  );
}
