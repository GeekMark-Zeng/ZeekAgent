import { record, records, type RecordValue } from "../../../../../packages/client-core/records";

const reservedIds = new Set(["START", "END", "__start__", "__end__"]);
const escapeToken = (value: string) =>
  value.replace(/~/g, "~0").replace(/\//g, "~1");

export function renameNode(
  document: RecordValue,
  id: string,
  nextId: string,
): RecordValue {
  const nodes = record(document.nodes);
  if (!Object.hasOwn(nodes, id))
    throw new Error("Select an existing node to rename.");
  if (!nextId.trim()) throw new Error("Node ID cannot be empty.");
  if (reservedIds.has(nextId))
    throw new Error("This node ID is reserved by the workflow engine.");
  if (id === nextId) return document;
  if (Object.hasOwn(nodes, nextId))
    throw new Error("A node with this ID already exists.");
  const rename = (value: unknown) => (value === id ? nextId : value);
  const prefix = `/nodes/${escapeToken(id)}`;
  const rewritePointer = (value: string) =>
    value === prefix || value.startsWith(`${prefix}/`)
      ? `/nodes/${escapeToken(nextId)}${value.slice(prefix.length)}`
      : value;
  // Only Binding leaves are references. Literal values, schemas, prompts and
  // external workflow/agent references must never be rewritten as node IDs.
  const rewriteBindings = (mapping: unknown): RecordValue =>
    Object.fromEntries(
      Object.entries(record(mapping)).map(([key, raw]) => {
        const binding = record(raw),
          keys = Object.keys(binding);
        if (
          keys.length === 1 &&
          keys[0] === "from" &&
          typeof binding.from === "string"
        )
          return [key, { from: rewritePointer(binding.from) }];
        if (keys.length === 1 && keys[0] === "value") return [key, raw];
        return [
          key,
          raw !== null && typeof raw === "object" && !Array.isArray(raw)
            ? rewriteBindings(raw)
            : raw,
        ];
      }),
    );
  const rewriteEdge = (edge: RecordValue): RecordValue => ({
    ...edge,
    from: rename(edge.from),
    to: rename(edge.to),
  });
  const display = record(document.display),
    studio = record(display.studio);
  return {
    ...document,
    entry: rename(document.entry),
    nodes: Object.fromEntries(
      Object.entries(nodes).map(([key, raw]) => {
        const node = record(raw);
        return [
          key === id ? nextId : key,
          {
            ...node,
            ...(node.bindings !== undefined
              ? { bindings: rewriteBindings(node.bindings) }
              : {}),
            ...(node.state_writes !== undefined
              ? { state_writes: rewriteBindings(node.state_writes) }
              : {}),
            ...(node.type === "branch"
              ? {
                  rules: records(node.rules).map((rule) => ({
                    ...rule,
                    to: rename(rule.to),
                  })),
                  default_to: rename(node.default_to),
                }
              : {}),
          },
        ];
      }),
    ),
    edges: records(document.edges).map(rewriteEdge),
    ...(Array.isArray(document.loops)
      ? {
          loops: records(document.loops).map((loop) => ({
            ...loop,
            entry: rename(loop.entry),
            back_edge: rewriteEdge(record(loop.back_edge)),
          })),
        }
      : {}),
    ...(document.output_bindings !== undefined
      ? { output_bindings: rewriteBindings(document.output_bindings) }
      : {}),
    ...(studio.nodes
      ? {
          display: {
            ...display,
            studio: {
              ...studio,
              nodes: Object.fromEntries(
                Object.entries(record(studio.nodes)).map(([key, value]) => [
                  key === id ? nextId : key,
                  value,
                ]),
              ),
            },
          },
        }
      : {}),
  };
}
