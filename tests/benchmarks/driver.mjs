import assert from "node:assert/strict";
import { runtime } from "../../evals/runners/runtime.mjs";
import { buildHelper } from "../../evals/runners/build.mjs";
import { endurance, saturation, screenshots } from "./workload.mjs";

const [mode, root] = process.argv.slice(2);
assert.equal(process.env.ZEEK_TEST_NATIVE_BROWSER, runtime, "Use npm run eval:load");
const observer = buildHelper("zeekagent-replay-job");
const scenarios = new Map([
  ["saturation", saturation],
  ["endurance", endurance],
  ["smoke", (root, observer) => endurance(root, observer, "smoke")],
  ["day", (root, observer) => endurance(root, observer, "24h")],
  ["screenshots", screenshots],
  ["studio", async (root, observer) => (await import("./studio.mjs")).studio(root, observer)],
]);
assert.ok(scenarios.has(mode));
console.log(JSON.stringify(await scenarios.get(mode)(root, observer)));
