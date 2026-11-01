// One admitted batch per owned process. No arbitrary Node code or host objects are exposed.
const fs = require("node:fs");
const path = require("node:path");
const { createInterface } = require("node:readline");
const scratch = process.env.ZEEK_VALIDATION_SCRATCH;
if (!scratch || !path.isAbsolute(scratch))
  throw new Error("Private browser scratch is required");
process.env.TEMP = process.env.TMP = process.env.TMPDIR = scratch;
process.env.PLAYWRIGHT_BROWSERS_PATH = "0";
const { chromium, webkit } = require("playwright-core");
const { perform, snapshot } = require("./actions.cjs");
const { observe, readDocumentFocus } = require("./observations.cjs");
const output = path.join(scratch, "browser-output");
fs.mkdirSync(output);
const lines = createInterface({ input: process.stdin });
const queue = [],
  waiting = [];
let inputClosed = false;
lines.on("line", (line) => {
  if (Buffer.byteLength(line) > 24000 || queue.length >= 2)
    throw new Error("Browser input exceeded its boundary");
  if (waiting.length) waiting.shift().resolve(line);
  else queue.push(line);
});
lines.on("close", () => {
  inputClosed = true;
  for (const request of waiting.splice(0))
    request.reject(new Error("Browser owner disconnected"));
});
const next = () =>
  queue.length
    ? Promise.resolve(queue.shift())
    : inputClosed
      ? Promise.reject(new Error("Browser owner disconnected"))
      : new Promise((resolve, reject) => waiting.push({ resolve, reject }));
const send = (value) => process.stdout.write(JSON.stringify(value) + "\n");
const acknowledge = async () => {
  if ((await next()) !== "continue")
    throw new Error("Browser continuation was not admitted");
};
async function main() {
  const scenario = JSON.parse(await next());
  const snapshotRoot = process.argv[2];
  const runtime = process.argv[3];
  process.env.ZEEK_BROWSER_SNAPSHOT = snapshotRoot;
  let instance;
  try {
    if (scenario.engine === "webview2") {
      instance = await require("./webview2.cjs").connect({
        chromium,
        runtime,
        scratch,
        snapshot: snapshotRoot,
      });
    } else if (scenario.engine === "webkit") {
      const browser = await webkit.launch({ headless: true, timeout: 15000 });
      const context = await browser.newContext({
        acceptDownloads: false,
        serviceWorkers: "block",
      });
      const page = await context.newPage();
      instance = {
        browser,
        page,
        processes: async () => [],
        close: () => browser.close(),
      };
    } else throw new Error("Engine must be selected explicitly");
    const { page, browser } = instance;
    page.setDefaultTimeout(5000);
    page.setDefaultNavigationTimeout(15000);
    await require("./preview.cjs").default({ page });
    const observations = observe(page, output);
    send({
      type: "ready",
      version: browser.version(),
      processes: await instance.processes(),
      worker_pid: process.pid,
      host_pid: instance.host_pid,
    });
    await acknowledge();
    const calls = [
      {
        tool: "browser_navigate",
        requirement: "Open fixed page",
        arguments: {
          url:
            "https://preview.zeek.invalid/" +
            scenario.entry_path.split("/").map(encodeURIComponent).join("/"),
        },
      },
      ...scenario.calls,
    ];
    for (let index = 0; index < calls.length; index++) {
      const call = calls[index];
      let step;
      try {
        const result = await perform(
          page,
          call.tool,
          call.arguments,
          output,
          index,
          observations,
        );
        if (observations.error) throw new Error(observations.error);
        step = {
          tool: call.tool,
          requirement: call.requirement || "",
          status: "success",
          ...result,
        };
      } catch (error) {
        step = {
          tool: call.tool,
          requirement: call.requirement || "",
          status: "error",
          text: error.message.slice(0, 8000),
          files: [],
        };
        const focus = await readDocumentFocus(page);
        if (focus) step.document_focus = focus;
      }
      try {
        step.files.push(await snapshot(page, output, index));
      } catch (error) {
        step.snapshot_error = error.message.slice(0, 1000);
      }
      send({
        type: "step",
        step,
        processes: await instance.processes(),
        worker_pid: process.pid,
        host_pid: instance.host_pid,
      });
      await acknowledge();
      if (step.status === "error") break;
    }
    send({ type: "done" });
  } finally {
    if (instance) await instance.close();
    lines.close();
    process.stdin.destroy();
  }
}
main().catch((error) => {
  process.stderr.write(error.stack + "\n");
  send({ type: "fatal", error: error.message.slice(0, 2000) });
  process.exitCode = 1;
  lines.close();
  process.stdin.destroy();
});
