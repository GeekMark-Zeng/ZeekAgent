import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import test from "node:test";
import { extractFile, getRawHeader, listPackage } from "@electron/asar";
import { FuseState, FuseV1Options, getCurrentFuseWire } from "@electron/fuses";
import { parse } from "yaml";
import { nativePrograms, verifyRuntime } from "../../tooling/packaging/native-runtime.mjs";
import { verifyService } from "../../tooling/development/service-inventory.mjs";

const studio = resolve(import.meta.dirname, "../..");
const config = parse(
  readFileSync(join(studio, "electron-builder.yml"), "utf8"),
);
const root = resolve(
  studio,
  process.env.STUDIO_TEST_PACKAGE_DIR ?? config.directories.output,
  "win-unpacked",
);
const executable = join(root, "zeekagent-studio.exe");
const resources = join(root, "resources");
const app = join(resources, "app.asar");

test("the shipped server registers the same methods and paths as the frozen client contract", () => {
  const inventory = verifyService(join(resources, "core-runtime", "zeekagent-server.exe"));
  assert.equal(inventory.checkedBinary, true);
});

test("the packaged runtime contains no retired interpreter, modules or script bundles", () => {
  const retired = /(?:^|[\\/])(?:python(?:w|\d+(?:_t)?)?\.(?:exe|dll|zip)|[^\\/]+\.(?:py[cwdi]?|pyx|whl|ipynb))$/i;
  const files = readdirSync(join(resources, "core-runtime"), { recursive: true });
  assert.deepEqual(files.filter((path) => retired.test(path)), []);
});

test("packaged service programs have no dependency on a developer runtime", { skip: process.platform !== "win32" }, () => {
  // Clearing PATH still leaves the build machine's VC runtime in System32.
  const installer = join(process.env["ProgramFiles(x86)"], "Microsoft Visual Studio/Installer/vswhere.exe");
  const options = { encoding: "utf8", windowsHide: true };
  const tool = execFileSync(installer, [
    "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
    "-find", String.raw`VC\Tools\MSVC\**\bin\Hostx64\x64\dumpbin.exe`, "-utf8",
  ], options).split(/\r?\n/).find((name) => name && existsSync(name));
  assert.ok(tool, "Install the Windows x64 MSVC build tools to inspect the shipped binaries.");
  const imports = [];
  const bundled = [...nativePrograms, "wxc-exec.exe", "browser_sdk/node.exe"].map(name => join("core-runtime", name));
  for (const name of [...bundled, "studio-maintenance.exe"]) {
    const output = execFileSync(tool, ["/nologo", "/dependents", join(resources, name)], options);
    assert.match(output, /kernel32\.dll/i, name);
    for (const dll of output.match(/^\s*(?:vcruntime|msvcp\d|msvcr\d|concrt|python|node)\S*\.dll\s*$/gim) ?? [])
      imports.push([name, dll.trim()]);
  }
  assert.deepEqual(imports, []);
});

test("the distribution carries only the Studio application archive", () => {
  assert.deepEqual(
    readdirSync(resources).filter((name) => name.endsWith(".asar")),
    ["app.asar"],
  );
});

test("the packaged main process, preload and renderer use the approved archive inputs", () => {
  const entries = listPackage(app).map((path) =>
    path.replaceAll("\\", "/").replace(/^\//, ""),
  );
  for (const path of entries) {
    assert.match(
      path,
      /^(?:dist(?:-desktop)?(?:\/|$)|apps(?:\/desktop(?:\/build-resources(?:\/icon\.ico)?)?)?$|package\.json$)/,
    );
    assert.doesNotMatch(path, /(?:\.map$|(?:^|\/)node_modules\/)/);
  }
  for (const path of [
    "dist-desktop/main.cjs",
    "dist-desktop/preload.cjs",
    "dist/index.html",
    "apps/desktop/build-resources/icon.ico",
  ]) {
    assert.deepEqual(
      extractFile(app, join(path)),
      readFileSync(join(studio, path)),
    );
  }
  assert.equal(
    JSON.parse(extractFile(app, "package.json").toString("utf8")).main,
    "dist-desktop/main.cjs",
  );
  const core = join(resources, "core-runtime");
  const trusted = JSON.parse(
    readFileSync(
      join(studio, "desktop-resources/core-runtime/studio-runtime.json"),
      "utf8",
    ),
  );
  assert.deepEqual(
    JSON.parse(readFileSync(join(core, "studio-runtime.json"), "utf8")),
    trusted,
  );
  assert.ok(verifyRuntime(core, trusted.sourceHash));
  const maintenance = readFileSync(join(resources, "studio-maintenance.exe"));
  const digest = createHash("sha256").update(maintenance).digest("hex");
  assert.ok(extractFile(app, "dist-desktop/main.cjs").includes(digest));
  assert.ok(existsSync(join(resources, "THIRD_PARTY_NOTICES.txt")));
});

test("the executable binds the actual archive header to its SHA-256 integrity entry", () => {
  const digest = createHash("sha256")
    .update(getRawHeader(app).headerString)
    .digest("hex");
  const entry = JSON.stringify({
    file: "resources\\app.asar",
    alg: "SHA256",
    value: digest,
  });
  assert.ok(readFileSync(executable).includes(entry));
});

test("the packaged Electron binary enforces the Studio fuse policy", async () => {
  const wire = await getCurrentFuseWire(executable);
  for (const name of [
    "RunAsNode",
    "EnableNodeOptionsEnvironmentVariable",
    "EnableNodeCliInspectArguments",
  ]) {
    assert.equal(wire[FuseV1Options[name]], FuseState.DISABLE, name);
  }
  for (const name of [
    "EnableCookieEncryption",
    "EnableEmbeddedAsarIntegrityValidation",
    "OnlyLoadAppFromAsar",
  ]) {
    assert.equal(wire[FuseV1Options[name]], FuseState.ENABLE, name);
  }
});
