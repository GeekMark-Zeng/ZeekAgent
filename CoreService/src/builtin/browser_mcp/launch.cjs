// Launch the official MCP server inside the already admitted native process boundary.
const fs = require("node:fs");
const path = require("node:path");

const scratch = process.env.ZEEK_VALIDATION_SCRATCH;
if (!scratch || !path.isAbsolute(scratch))
  throw new Error("Private browser scratch is required.");
process.env.TEMP = process.env.TMP = process.env.TMPDIR = scratch;
process.env.PLAYWRIGHT_BROWSERS_PATH = "0";
const runtime = process.argv[2];
const snapshot = process.argv[3];
if (!runtime || !snapshot)
  throw new Error("A fixed runtime and snapshot are required.");
const output = path.join(scratch, "browser-output");
fs.mkdirSync(output);
process.env.ZEEK_BROWSER_SNAPSHOT = snapshot;
const config = {
  browser: {
    browserName: "webkit",
    isolated: true,
    launchOptions: { headless: true, timeout: 15000 },
    contextOptions: { acceptDownloads: false, serviceWorkers: "block" },
  },
  webmcp: false,
  capabilities: ["core", "vision", "testing"],
  outputDir: output,
  imageResponses: "allow",
  codegen: "none",
  timeouts: { action: 5000, navigation: 15000 },
};
const configPath = path.join(scratch, "browser-config.json");
fs.writeFileSync(configPath, JSON.stringify(config));
const cli = path.join(runtime, "node_modules", "@playwright", "mcp", "cli.js");
process.argv = [
  process.execPath,
  cli,
  "--config",
  configPath,
  "--init-page",
  path.join(__dirname, "preview.cjs"),
  "--idle-timeout",
  "0",
  "--no-webmcp",
];
require(cli);
