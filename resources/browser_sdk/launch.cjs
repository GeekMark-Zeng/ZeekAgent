// Single-use controller launched in a network-denied Windows process container.
// Only the owner can supply a resource or release an admitted action.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { createInterface } = require("node:readline");
const scratch = process.env.ZEEK_VALIDATION_SCRATCH;
if (!scratch || !path.isAbsolute(scratch))
  throw new Error("Private browser scratch is required");
process.env.TEMP = process.env.TMP = process.env.TMPDIR = scratch;
process.env.PLAYWRIGHT_BROWSERS_PATH = "0";
const { webkit } = require("playwright-core");
const { runScenario } = require("./scenario-runner.cjs");
const output = path.join(scratch, "browser-output");
fs.mkdirSync(output);
const lines = createInterface({ input: process.stdin });
const stream = lines[Symbol.asyncIterator]();
const next = async (limit) => {
  const line = await stream.next();
  if (line.done || Buffer.byteLength(line.value) > limit)
    throw new Error("Browser owner disconnected or input exceeded the frame limit");
  return JSON.parse(line.value);
};
const send = (kind, payload) => process.stdout.write(JSON.stringify({ kind, payload }) + "\n");
const chunkSize = 512 * 1024;
const maxBytes = 16 * 1024 * 1024;

// Page requests may arrive concurrently, even between two action checkpoints.
// Keep each request and its reply together on the private duplex stream.
let tail = Promise.resolve();
function exchange(kind, payload) {
  const call = tail.then(async () => {
    send(kind, payload);
    return next(1024 * 1024);
  });
  tail = call.then(() => {}, () => {});
  return call;
}
let resources = Promise.resolve();
function readResource(path) {
  const read = resources.then(() => load(path));
  resources = read.then(() => {}, () => {});
  return read;
}
async function load(path) {
  const parts = [];
  let offset = 0;
  do {
    const reply = await exchange("resource", { path, offset });
    if (reply.missing) throw new Error("Undeclared snapshot resource");
    const bytes = Buffer.from(reply.data, "base64");
    offset += bytes.length;
    if (bytes.length > chunkSize || offset > maxBytes || (!reply.final && !bytes.length))
      throw new Error("Resource exceeds the bounded stream");
    parts.push(bytes);
    if (reply.final) return Buffer.concat(parts);
  } while (offset < maxBytes);
  throw new Error("Truncated resource stream");
}
async function upload({ filename, kind, media_type }) {
  if (path.basename(filename) !== filename)
    throw new Error("Invalid browser artifact name");
  const location = path.join(output, filename);
  const stat = fs.lstatSync(location);
  if (!stat.isFile() || stat.size > maxBytes || stat.nlink !== 1)
    throw new Error("Invalid browser artifact");
  const content = fs.readFileSync(location);
  const digest = createHash("sha256").update(content).digest("hex");
  for (let offset = 0; offset < Math.max(1, content.length); offset += chunkSize) {
    const chunk = content.subarray(offset, offset + chunkSize);
    await exchange("artifact", {
      name: filename, kind, media_type, digest, offset, data: chunk.toString("base64"),
      final: offset + chunk.length === content.length,
    });
  }
}

async function main() {
  const scenario = await next(24000);
  if (scenario.engine !== "webkit" || scenario.entry_mode || scenario.service)
    throw new Error("Only WebKit preview is available here");
  // The broker mounts individually verified files. Resolve Playwright's own
  // exact image instead of granting directory enumeration to a dependency scan.
  const executablePath = webkit.executablePath();
  if (path.basename(executablePath) !== "Playwright.exe" ||
      !executablePath.startsWith(path.join(__dirname, "node_modules", "playwright-core", ".local-browsers") + path.sep))
    throw new Error("The registered WebKit runtime is unavailable");
  const browser = await webkit.launch({ headless: true, timeout: 15000, executablePath });
  try {
    const context = await browser.newContext({
      acceptDownloads: false,
      serviceWorkers: "block",
    });
    await context.clearPermissions();
    const page = await context.newPage();
    await require("./preview.cjs").default({ page, readResource });
    const noNode = await page.evaluate(
      () => typeof globalThis.process === "undefined" && typeof globalThis.require === "undefined",
    );
    await exchange("ready", {
      engine: browser.browserType().name(),
      version: browser.version(),
      security: {
        isolated_session: browser.contexts().length === 1 && context.pages().length === 1,
        node_integration_disabled: noNode,
      },
    });
    await runScenario({
      page,
      scenario,
      output,
      checkpoint: async (kind, payload) => {
        if (kind === "step")
          for (const file of payload.step.files) await upload(file);
        return exchange(kind, payload);
      },
    });
    await context.close();
    for (const filename of ["console-messages.jsonl", "network-requests.jsonl"])
      await upload({ filename, kind: "log", media_type: "text/plain" });
  } finally {
    await browser.close();
  }
  send("done", {});
}
main().catch((error) => {
  // Paths, stack traces and worker diagnostics stay inside the container.
  process.stderr.write(String(error.stack || error).slice(0, 4096) + "\n");
  send("fatal", { phase: "preparation", error: "The isolated WebKit browser failed to start." });
  process.exitCode = 1;
}).finally(() => {
  lines.close();
  process.stdin.destroy();
});
