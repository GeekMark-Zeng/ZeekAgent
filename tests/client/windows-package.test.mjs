import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import test from "node:test";
import { extractFile, getRawHeader, listPackage } from "@electron/asar";
import { FuseState, FuseV1Options, getCurrentFuseWire } from "@electron/fuses";
import { parse } from "yaml";
import { verifyRuntime } from "../../tooling/packaging/native-runtime.mjs";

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
  assert.ok(!existsSync(join(core, "python.exe")));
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
