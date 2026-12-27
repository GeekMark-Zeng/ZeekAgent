import { spawnSync } from "node:child_process";

import { nativeCommand } from "./development/core-command.mjs";
import { layout } from "./layout.mjs";

const { repository } = layout();
const [task, ...args] = process.argv.slice(2);
const result = spawnSync("cargo", nativeCommand(task, args, repository), {
  cwd: repository, stdio: "inherit", windowsHide: true,
});
if (result.error) {
  console.error(result.error.message);
  if (result.error.code === "ENOENT") console.error("Install the Rust toolchain and run npm run core:setup.");
}
process.exitCode = result.status ?? 1;
