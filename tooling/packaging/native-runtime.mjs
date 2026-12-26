import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  copyFileSync,
  existsSync,
  readFileSync,
  readdirSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { basename, dirname, isAbsolute, join, relative, sep } from "node:path";

export const nativePrograms = [
  "zeekagent.exe",
  "zeekagent-server.exe",
  "zeekagent-supervisor.exe",
  "zeekagent-monitor.exe",
  "zeekagent-browser-worker.exe",
  "zeekagent-migrate.exe",
];
export const target = "x86_64-pc-windows-msvc";
const packages = [
  "zeekagent",
  "zeekagent-server",
  "zeekagent-supervisor",
  "zeekagent-migrate",
];
const version = 1;

export function checked(root, file, args) {
  const result = spawnSync(file, args, {
    cwd: root,
    windowsHide: true,
    encoding: "utf8",
    maxBuffer: 80 * 1024 * 1024,
    stdio: ["ignore", "pipe", "inherit"],
  });
  if (result.error) throw result.error;
  if (result.status !== 0)
    throw new Error(basename(file) + " exited with " + result.status);
  return result.stdout.trim();
}

// The helper is always from the newly verified staging tree. Neither
// profile is allowed to select an executable, a command or a candidate.
export function checkStudioUpdate(stage, destination, env = process.env) {
  const local = env.LOCALAPPDATA || env.APPDATA;
  if (!local || !isAbsolute(local) || (env.STUDIO_PROFILE_DIR && !isAbsolute(env.STUDIO_PROFILE_DIR)))
    throw new Error("Studio profile locations must be absolute before refreshing CoreService.");
  const homes = new Set([join(local, "dev.zeekagent.studio")]);
  if (env.STUDIO_PROFILE_DIR) homes.add(env.STUDIO_PROFILE_DIR);
  for (const home of homes) {
    const probe = spawnSync(
      join(stage, "zeekagent-migrate.exe"),
      ["check-runtime-update", "--studio-home", home, "--runtime", destination],
      { cwd: stage, windowsHide: true, encoding: "utf8", timeout: 15000, maxBuffer: 4096 },
    );
    if (probe.error || probe.status !== 0 || probe.stdout.trim() !== '{"replaceable":true}')
      throw new Error(
        "Studio cannot safely replace CoreService. Preserve the original programs and check the offline cutover status.",
      );
  }
}

function sha(path) {
  return createHash("sha256").update(readFileSync(path)).digest("hex");
}

function licenseText(pkg) {
  const dir = dirname(pkg.manifest_path);
  const header = [
    pkg.name + " " + pkg.version,
    pkg.repository,
    pkg.license,
  ].filter(Boolean);
  const files = readdirSync(dir).filter((name) =>
    /^(licen[sc]e|notice|copying|copyright|unlicense)([._-]|$)/i.test(name),
  );
  if (pkg.license_file) files.push(pkg.license_file);
  const includes = new Set();
  for (const name of [...new Set(files)].sort()) {
    const path = join(dir, name);
    if (
      !existsSync(path) ||
      !statSync(path).isFile() ||
      statSync(path).size > 1024 * 1024
    )
      continue;
    const text = readFileSync(path, "utf8").trim();
    if (text && !includes.has(text)) {
      header.push(name, text);
      includes.add(text);
    }
  }
  return header.join("\n");
}

function dependencyGraph(root) {
  return JSON.parse(
    checked(root, "cargo", [
      "metadata",
      "--locked",
      "--offline",
      "--format-version",
      "1",
      "--filter-platform",
      target,
    ]),
  );
}

function profileNotice(root) {
  const folder = join(root, "resources/providers/model-profiles");
  const sources = ["langchain-openai", "langchain-anthropic"].map((name) => {
    const entry = JSON.parse(readFileSync(join(folder, name + ".json"), "utf8"));
    if (entry.package !== name || !/^\d+\.\d+\.\d+$/.test(entry.version))
      throw new Error("Invalid profile reference origin.");
    return entry.package + " " + entry.version;
  });
  const text = readFileSync(join(folder, "LICENSE"), "utf8");
  if (!text.startsWith("MIT License") || !text.includes("LangChain, Inc."))
    throw new Error("The profile reference notice is unavailable.");
  return [
    "Model profile data",
    ...sources,
    "Derived from https://github.com/sst/models.dev",
    text,
  ].join("\n");
}

export function writeNativeNotices(root, stage, meta) {
  const nodes = new Map(meta.resolve.nodes.map((node) => [node.id, node]));
  const closure = new Set();
  function visit(id) {
    if (closure.has(id)) return;
    closure.add(id);
    for (const edge of nodes.get(id).deps) {
      if (edge.dep_kinds.some((info) => info.kind === null)) visit(edge.pkg);
    }
  }
  for (const pkg of meta.packages) {
    if (!pkg.source && packages.includes(pkg.name)) visit(pkg.id);
  }
  const published = meta.packages.filter(
    (pkg) => pkg.source && closure.has(pkg.id),
  );
  const sections = published
    .sort((a, b) => a.id.localeCompare(b.id, "en"))
    .map(licenseText);
  if (!sections.length)
    throw new Error("The native dependency inventory is empty.");
  sections.push(profileNotice(root));
  writeFileSync(join(stage, "RUST-NOTICES.txt"), sections.join("\n\n") + "\n");
}

export function prepareNative(root, stage) {
  // Keep build scripts and procedural macros on the host. Only shipped
  // targets (including their C dependencies) use the static MSVC runtime.
  const builds = checked(root, "cargo", [
    "build",
    "--target",
    target,
    "--config",
    `target.${target}.rustflags=["-Ctarget-feature=+crt-static"]`,
    "--release",
    "--locked",
    "--bins",
    "--message-format=json-render-diagnostics",
    ...packages.flatMap((name) => ["-p", name]),
  ]);
  const expected = new Set(nativePrograms);
  for (const line of builds.split(/\r?\n/)) {
    const output = JSON.parse(line);
    if (
      output.reason !== "compiler-artifact" ||
      !output.executable ||
      !output.target.kind.includes("bin")
    )
      continue;
    const name = basename(output.executable);
    if (
      !expected.delete(name) ||
      !isAbsolute(output.executable) ||
      output.profile.test ||
      output.profile.opt_level === "0" ||
      output.profile.debug_assertions
    ) {
      throw new Error("Unexpected executable in the native release.");
    }
    copyFileSync(output.executable, join(stage, name));
  }
  if (expected.size)
    throw new Error("Missing native images " + [...expected].join(", "));
  const mxc = join(root, "resources/vendor/mxc/win32-x86_64");
  const manifest = JSON.parse(readFileSync(join(mxc, "manifest.json"), "utf8"));
  const broker = join(mxc, "wxc-exec.exe");
  if (
    manifest.sha256 !== sha(broker) ||
    manifest.bytes !== statSync(broker).size
  ) {
    throw new Error(
      "The isolation broker does not match the pinned distribution.",
    );
  }
  copyFileSync(broker, join(stage, "wxc-exec.exe"));
  copyFileSync(join(mxc, "LICENSE.md"), join(stage, "MXC-LICENSE.md"));
  writeNativeNotices(root, stage, dependencyGraph(root));
  const contract = JSON.parse(
    readFileSync(join(root, "contracts/api/openapi/openapi.json"), "utf8"),
  );
  const routes = Object.values(contract.paths)
    .flatMap((group) => Object.values(group))
    .map((s) => s.operationId)
    .filter(Boolean)
    .sort();
  const observed = JSON.parse(
    checked(root, join(stage, "zeekagent-server.exe"), ["--surface"]),
  );
  const actual = observed.operations.map((s) => s.id).sort();
  if (JSON.stringify(actual) !== JSON.stringify(routes))
    throw new Error("The release is missing API operations.");
  return routes.length;
}

function inventory(dir, root = dir) {
  const files = {};
  for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) =>
    a.name.localeCompare(b.name, "en"),
  )) {
    const path = join(dir, entry.name);
    if (entry.isSymbolicLink())
      throw new Error("Linked resource in the generated runtime.");
    if (entry.isDirectory()) Object.assign(files, inventory(path, root));
    else if (dir !== root || entry.name !== "studio-runtime.json") {
      const name = relative(root, path).split(sep).join("/");
      if (
        /(?:^|\/)(?:pythonw?\d*\.(?:dll|exe)|[^/]+\.(?:pyd|pyc|whl|py)|langgraph|langchain|site-packages)(?:$|\/)/i.test(
          name,
        )
      ) {
        throw new Error("Legacy service files in the native distribution.");
      }
      files[name] = { bytes: statSync(path).size, sha256: sha(path) };
    }
  }
  return files;
}

export function writeReceipt(stage, sourceHash, operations, compiler) {
  const files = inventory(stage);
  const receipt = { version, target, sourceHash, operations, compiler, files };
  writeFileSync(
    join(stage, "studio-runtime.json"),
    JSON.stringify(receipt, null, 2) + "\n",
  );
}

export function verifyRuntime(directory, sourceHash) {
  try {
    const previous = JSON.parse(
      readFileSync(join(directory, "studio-runtime.json"), "utf8"),
    );
    if (
      previous.version !== version ||
      previous.sourceHash !== sourceHash ||
      previous.target !== target ||
      !Number.isInteger(previous.operations) ||
      previous.operations < 1
    )
      return false;
    for (const name of [
      ...nativePrograms,
      "wxc-exec.exe",
      "RUST-NOTICES.txt",
      "MXC-LICENSE.md",
      "browser_sdk/node.exe",
      "browser_sdk/NODE-LICENSE.txt",
      "browser_sdk/electron.cjs",
      "browser_sdk/launch.cjs",
      "browser_sdk/schemas.json",
    ]) {
      if (!previous.files[name]?.bytes) return false;
    }
    return (
      JSON.stringify(previous.files) === JSON.stringify(inventory(directory))
    );
  } catch {
    return false;
  }
}
