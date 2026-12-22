import { join } from "node:path";
import { layout } from "./layout.mjs";

import { checkClientImports } from "./development/check-client-imports.mjs";
import { checkRustWorkspace } from "./development/check-rust-architecture.mjs";

const { repository } = layout();
const violations = [
  ...checkClientImports(join(repository, "packages")),
  ...checkRustWorkspace(repository),
];
if (violations.length) throw new Error("Architecture boundary violations:\n" + violations.join("\n"));
console.log("Checked client imports and native workspace dependencies.");
