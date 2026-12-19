import { expect, it } from "vitest";
import { renameNode } from "../../apps/studio/src/features/workflows/rename-node";
import { newDocument, newNode } from "../../apps/studio/src/features/workflows/workflow-model";
import { record } from "../../packages/client-core/records";

it("renames graph endpoints, loop declarations, binding references and display positions together", () => {
  const source = {
    ...newDocument(),
    nodes: {
      start: newNode("agent"),
      route: {
        ...newNode("branch"),
        default_to: "start",
        rules: [{ when: { "==": [1, 1] }, to: "start" }],
        bindings: { query: { from: "/nodes/start/output/text" } },
        state_writes: { last: { text: { from: "/nodes/start/output/text" } } },
      },
    },
    edges: [{ from: "start", to: "route" }],
    loops: [
      {
        id: "start",
        entry: "start",
        counter: "start",
        back_edge: { from: "route", to: "start" },
        max_iterations: 3,
      },
    ],
    output_bindings: { result: { from: "/nodes/start/output" } },
    display: {
      name: "start",
      studio: {
        nodes: { start: { x: 180, y: 230, label: "Draft" } },
        zoom: 0.8,
      },
    },
  };
  const before = structuredClone(source);
  const next = renameNode(source, "start", "draft");
  expect(Object.keys(record(next.nodes))).toEqual(["draft", "route"]);
  expect(next.entry).toBe("draft");
  expect(next.edges).toEqual([{ from: "draft", to: "route" }]);
  expect(record(next.nodes).route).toMatchObject({
    default_to: "draft",
    rules: [{ when: { "==": [1, 1] }, to: "draft" }],
    bindings: { query: { from: "/nodes/draft/output/text" } },
    state_writes: { last: { text: { from: "/nodes/draft/output/text" } } },
  });
  expect(next.loops).toEqual([
    {
      ...source.loops[0],
      entry: "draft",
      back_edge: { from: "route", to: "draft" },
    },
  ]);
  expect(next.output_bindings).toEqual({
    result: { from: "/nodes/draft/output" },
  });
  expect(next.display).toEqual({
    name: "start",
    studio: { nodes: { draft: { x: 180, y: 230, label: "Draft" } }, zoom: 0.8 },
  });
  expect(source).toEqual(before);
});

it("escapes node IDs in JSON pointers while preserving literal data and other scopes", () => {
  const source = {
    ...newDocument(),
    entry: "a/b~c",
    nodes: {
      "a/b~c": {
        ...newNode("agent"),
        prompt: "/nodes/a~1b~0c/output",
        bindings: {
          match: { from: "/nodes/a~1b~0c/output/value" },
          other: { from: "/nodes/a~1b~0c-extra/output" },
          input: { from: "/input/a~1b~0c" },
          literal: { value: { from: "/nodes/a~1b~0c/output" } },
        },
        state_writes: { literal: { value: ["a/b~c"] } },
        output_schema: { const: "/nodes/a~1b~0c/output" },
      },
    },
    edges: [],
  };
  const node = record(
    record(renameNode(source, "a/b~c", "next/~step").nodes)["next/~step"],
  );
  expect(node).toEqual({
    ...source.nodes["a/b~c"],
    bindings: {
      ...source.nodes["a/b~c"].bindings,
      match: { from: "/nodes/next~1~0step/output/value" },
    },
  });
});

it.each(["", " ", "START", "END", "__start__", "__end__", "existing"])(
  "rejects unavailable node ID %j without modifying the document",
  (candidate) => {
    const source = {
      ...newDocument(),
      nodes: { start: newNode("agent"), existing: newNode("approval") },
    };
    const before = structuredClone(source);
    expect(() => renameNode(source, "start", candidate)).toThrow();
    expect(source).toEqual(before);
  },
);

it("keeps the same document for an unchanged ID and rejects missing source nodes", () => {
  const source = newDocument();
  expect(renameNode(source, "start", "start")).toBe(source);
  expect(() => renameNode(source, "missing", "next")).toThrow("existing node");
});
