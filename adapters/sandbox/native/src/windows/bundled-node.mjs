// This file is compiled into the host. The OS container remains responsible
// for all access checks. Do not grant access to a parent project's metadata.
import { lstatSync, realpathSync } from "node:fs";
import { registerHooks } from "node:module";
import { dirname, extname, isAbsolute, join, relative, sep } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

process.env.TEMP = process.env.TMP = process.env.TMPDIR = process.env.ZEEK_COMMAND_SCRATCH;
const root = process.env.ZEEK_NODE_WORKSPACE;
let boundary;

function standaloneEntry(specifier) {
  const url = new URL(specifier);
  if (url.host || url.search || url.hash) return;
  const entry = fileURLToPath(url);
  const name = relative(root, entry);
  if (!name || name === ".." || name.startsWith(".." + sep) || isAbsolute(name)) return;
  if (extname(entry) !== ".js" || name.split(sep).includes("node_modules")) return;
  if (relative(entry, realpathSync.native(entry)) !== "") return;
  // A malformed or inaccessible manifest inside the project is a real error.
  // It must never be hidden by switching to default module resolution.
  for (let dir = dirname(entry); ; dir = dirname(dir)) {
    if (lstatSync(join(dir, "package.json"), { throwIfNoEntry: false })) return;
    if (!relative(root, dir)) return name;
    if (dirname(dir) === dir) return;
  }
}

if (root && isAbsolute(root)) {
  registerHooks({
    resolve(specifier, context, nextResolve) {
      try {
        return nextResolve(specifier, context);
      } catch (error) {
        if (error.code !== "ERR_INVALID_PACKAGE_CONFIG" || context.parentURL || !specifier.startsWith("file:")) {
          throw error;
        }
        const name = standaloneEntry(specifier);
        if (!name) throw error;
        // In a nested project, Node may seek package.json above its granted
        // root. Keep format detection and dependency loading in Node itself.
        if (!boundary) {
          const { create, RealFSProvider } = process.getBuiltinModule("node:vfs");
          boundary = create(new RealFSProvider(root), { emitExperimentalWarning: false }).mount();
        }
        return nextResolve(pathToFileURL(join(boundary, name)).href, context);
      }
    },
  });
}
