import { EventEmitter } from "node:events";
import { createRequire } from "node:module";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { resolve, join, sep } from "node:path";
import { expect, it } from "vitest";

const { runScenario } = createRequire(import.meta.url)(
  "../../CoreService/src/builtin/browser_sdk/scenario-runner.cjs",
);

it("rejects a later malformed expression before navigation or any earlier page action", async () => {
  const owner = resolve("../.dev/studio-client/tmp/browser-preflight");
  await mkdir(owner, { recursive: true });
  const output = await mkdtemp(join(owner, "run-"));
  if (!output.startsWith(owner + sep))
    throw new Error("Test root escaped its owner.");
  let navigations = 0;
  const page = Object.assign(new EventEmitter(), {
    setDefaultTimeout: () => {},
    setDefaultNavigationTimeout: () => {},
    goto: async () => {
      navigations++;
    },
    url: () => "about:blank",
    evaluate: async (fn: (value: unknown) => unknown, value: unknown) =>
      fn(value),
    locator: () => ({ ariaSnapshot: async () => "Blank page" }),
  });
  const marker = "__zeekPreflightExecuted";
  delete (globalThis as Record<string, unknown>)[marker];
  try {
    const steps = await runScenario({
      page,
      output,
      checkpoint: async () => {},
      scenario: {
        entry_path: "index.html",
        calls: [
          {
            tool: "browser_evaluate",
            arguments: { function: `() => { globalThis.${marker}=true; }` },
          },
          {
            tool: "browser_verify_expression",
            arguments: { function: "() => true)" },
          },
        ],
      },
    });
    expect(navigations).toBe(0);
    expect((globalThis as Record<string, unknown>)[marker]).toBeUndefined();
    expect(steps).toHaveLength(1);
    expect(steps[0]).toMatchObject({
      status: "error",
      tool: "browser_navigate",
    });
    expect(steps[0].text).toContain("calls[1].arguments.function");
    expect(steps[0].text).toContain("No scenario action was executed");
  } finally {
    delete (globalThis as Record<string, unknown>)[marker];
    await rm(output, { recursive: true, force: true });
  }
});
