import { describe, it, expect } from "vitest";
import {
  newDocument,
  newNode,
  graphNodes,
  graphEdges,
  moveNodes,
  removeNode,
  debugControl,
} from "../../apps/studio/src/features/workflows/workflow-model";
import { validateBody } from "../../packages/client-core/settings/schema-tools";
describe("workflow documents", () => {
  it("preserves typed state, bindings, loops and custom display when moving a node", () => {
    const source = {
      ...newDocument(),
      initial_state: { count: 0 },
      loops: [{ id: "retry" }],
      display: { custom: { color: "blue" } },
    };
    const moved = moveNodes(source, [
      { id: "start", position: { x: 104, y: 207 } },
    ]);
    expect({ ...moved, display: source.display }).toEqual(source);
    expect(
      graphNodes(moved).find((node) => node.id === "start")?.position,
    ).toEqual({ x: 104, y: 207 });
    expect(moved.display).toMatchObject({ custom: { color: "blue" } });
  });
  it("draws branch routes without adding unconditional execution edges", () => {
    const document = {
      ...newDocument(),
      nodes: {
        start: {
          ...newNode("branch"),
          rules: [{ when: { var: "/input/ok" }, to: "next" }],
          default_to: "END",
        },
        next: newNode("approval"),
      },
      edges: [{ from: "next", to: "END" }],
    };
    expect(
      graphEdges(document).map((edge) => [edge.source, edge.target]),
    ).toEqual([
      ["next", "END"],
      ["start", "next"],
      ["start", "END"],
    ]);
    expect(document.edges).toHaveLength(1);
    expect(
      graphEdges(document)
        .filter((edge) => edge.id.startsWith("route:"))
        .every((edge) => edge.deletable === false),
    ).toBe(true);
  });
  it("removes references and loops for a deleted node while preserving other state", () => {
    const document = {
      ...newDocument(),
      nodes: {
        start: newNode("agent"),
        route: {
          ...newNode("branch"),
          rules: [{ to: "start" }],
          default_to: "start",
        },
      },
      edges: [{ from: "route", to: "start" }],
      loops: [{ entry: "start" }],
      initial_state: { x: 1 },
    };
    expect(removeNode(document, "start")).toMatchObject({
      nodes: { route: { rules: [], default_to: "END" } },
      entry: "route",
      edges: [],
      loops: [],
      initial_state: { x: 1 },
    });
    expect(removeNode(document, "END")).toBe(document);
  });
  it("creates contract-valid agent and approval drafts with all required document schemas", () => {
    for (const kind of ["agent", "approval", "branch"] as const)
      expect(
        validateBody("createWorkflow", {
          name: "Flow",
          write_scope: { scope: "user" },
          document: { ...newDocument(), nodes: { start: newNode(kind) } },
        }),
      ).toEqual([]);
  });
  it("ties a debug action to the paused run generation and matching checkpoint", () => {
    const checkpoint = { thread_id: "t", checkpoint_id: "c" };
    const run = {
      status: "paused",
      checkpoint_sync: "confirmed",
      version: 7,
      generation: 3,
      checkpoint_ref: checkpoint,
    };
    expect(debugControl(run, { checkpoint_ref: checkpoint })).toEqual({
      expected_version: 7,
      expected_generation: 3,
      checkpoint_ref: checkpoint,
    });
    expect(() =>
      debugControl(
        { ...run, status: "running" },
        { checkpoint_ref: checkpoint },
      ),
    ).toThrow("paused");
    expect(() =>
      debugControl(run, {
        checkpoint_ref: { ...checkpoint, checkpoint_id: "old" },
      }),
    ).toThrow("changed");
  });
  it("compares checkpoint identity independently of JSON property order", () => {
    const run = {
      status: "paused",
      checkpoint_sync: "confirmed",
      version: 2,
      generation: 1,
      checkpoint_ref: { thread_id: "t", checkpoint_id: "c" },
    };
    expect(
      debugControl(run, {
        checkpoint_ref: { checkpoint_id: "c", thread_id: "t" },
      }).expected_version,
    ).toBe(2);
  });
  it("allows an explicit replacement of one waiting node while keeping step restricted", () => {
    const run = {
      status: "waiting_input",
      checkpoint_sync: "confirmed",
      version: 2,
      generation: 1,
      checkpoint_ref: { checkpoint_id: "c" },
    };
    expect(
      debugControl(run, { checkpoint_ref: run.checkpoint_ref }, true)
        .expected_version,
    ).toBe(2);
    expect(() =>
      debugControl(run, { checkpoint_ref: run.checkpoint_ref }),
    ).toThrow("paused");
  });
});
