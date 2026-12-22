import { spawnSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { dirname, isAbsolute, join, relative, sep } from "node:path";

// Cargo expands inherited dependencies, target tables and aliases. Inspect
// every declared production and build edge without resolving registry crates.
function members(repository) {
  const root = realpathSync.native(repository);
  const result = spawnSync(
    "cargo",
    [
      "metadata", "--manifest-path", join(root, "Cargo.toml"),
      "--format-version", "1", "--no-deps", "--locked", "--offline",
    ],
    { cwd: root, encoding: "utf8", windowsHide: true, maxBuffer: 8 * 1024 * 1024 },
  );
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error("Cannot inspect Cargo workspace.\n" + result.stderr.trim());
  const metadata = JSON.parse(result.stdout);
  if (metadata.version !== 1 || relative(root, realpathSync.native(metadata.workspace_root)) !== "") {
    throw new Error("Expected metadata for the selected Cargo workspace.");
  }
  const ids = new Set(metadata.workspace_members);
  const packages = new Map();
  for (const entry of metadata.packages) {
    if (!ids.delete(entry.id)) throw new Error("Unexpected Cargo package " + entry.name);
    const location = within(root, dirname(entry.manifest_path));
    if (!location || packages.has(location)) throw new Error("Expected a virtual workspace with distinct members.");
    const [layer, component] = location.split("/");
    packages.set(location, { location, layer, component, entry, edges: [] });
  }
  if (ids.size || !packages.size) throw new Error("Incomplete Cargo workspace metadata.");

  for (const member of packages.values()) {
    for (const dep of member.entry.dependencies) {
      if (dep.kind === "dev") continue;
      const target = dep.path && packages.get(within(root, dep.path));
      member.edges.push({ dep, target });
    }
  }
  return { root, packages };
}

function within(root, directory) {
  function checked(path) {
    const name = relative(root, path);
    if (name === ".." || name.startsWith(".." + sep) || isAbsolute(name)) {
      throw new Error("A local Cargo path is outside the workspace.");
    }
    return name;
  }
  checked(directory);
  const name = checked(realpathSync.native(directory));
  return (process.platform === "win32" ? name.toLowerCase() : name).split(sep).join("/");
}

const inner = new Set(["core", "harnesses"]);
const development = new Set(["tooling", "tests", "evals", "experiments"]);
const pure = new Set(["domain", "kernel", "security", "ports"]);
const infrastructure = new Set(["application", "runtime", "scheduler"]);
const drivers = [
  /^(?:rusqlite|libsqlite3-sys|sqlite|sqlx|diesel|postgres|tokio-postgres)(?:-|$)/,
  /^(?:windows|winapi|libc|nix|axum|reqwest|ureq|hyper|http|tower-http|tonic)(?:-|$)/,
  /^(?:async-openai|openai|anthropic|aws-sdk)(?:-|$)/,
];
// The verification layer parses Python source as data. Static parsers
// have no interpreter and do not start the old service.
const interpreter = /^(?:pyo3(?:-.+)?|cpython|python\d*-sys|rust-cpython|rustpython(?:-vm|-stdlib)?)$/;

function boundary(member, { dep, target }) {
  const { layer, component } = member;
  if (dep.path && !target) return "path dependency outside workspace membership";
  if (interpreter.test(dep.name)) return "legacy interpreter in native runtime";
  if (inner.has(layer) && drivers.some((pattern) => pattern.test(dep.name))) {
    return "storage, platform or transport driver in core policy";
  }
  if (!target) return;
  if (development.has(target.layer)) return "tooling or fixtures in production";
  if (layer === "adapters" && target.layer === "apps") return "adapter depends on an application";
  if (inner.has(layer) && target.layer !== "core") {
    if (target.layer === "harnesses" && (layer === "harnesses" || component === "runtime")) return;
    return "core policy depends on an outer layer";
  }
}

function describe({ dep, target }) {
  const details = [
    dep.rename && "as " + dep.rename,
    dep.kind,
    dep.optional && "optional",
    dep.target,
  ].filter(Boolean);
  return (target?.location ?? dep.name) + (details.length ? " (" + details.join(", ") + ")" : "");
}

// A pure domain must also stay independent of the asynchronous scheduler
// through helper crates. Only workspace edges are visible with --no-deps.
function checkPure(member, issues) {
  const seen = new Set([member]);
  const queue = [[member, member.location]];
  for (const [current, path] of queue) {
    for (const edge of current.edges) {
      const { target, dep } = edge;
      const next = path + " -> " + describe(edge);
      if (dep.name === "tokio" || (target?.layer === "core" && infrastructure.has(target.component))) {
        issues.add("pure domain depends on execution infrastructure: " + next);
      } else if (target?.layer === "core" && !seen.has(target)) {
        seen.add(target);
        queue.push([target, next]);
      }
    }
  }
}

export function checkRustWorkspace(repository) {
  const issues = new Set();
  const { root, packages } = members(repository);
  for (const member of packages.values()) {
    if (development.has(member.layer) && !member.location.startsWith("tooling/migration/")) continue;
    for (const target of member.entry.targets) {
      if (target.kind.some((kind) => ["bench", "example", "test"].includes(kind))) continue;
      const source = within(root, target.src_path);
      if (!source.startsWith(member.location + "/")) {
        issues.add("production target outside its crate: " + member.location + " -> " + source);
      }
    }
    for (const edge of member.edges) {
      const reason = boundary(member, edge);
      if (reason) issues.add(reason + ": " + member.location + " -> " + describe(edge));
    }
    if (member.layer === "core" && pure.has(member.component)) checkPure(member, issues);
  }
  return [...issues].sort();
}
