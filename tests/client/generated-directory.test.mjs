import { test } from "node:test";
import assert from "node:assert/strict";
import {
  mkdtempSync,
  mkdirSync,
  copyFileSync,
  readFileSync,
  writeFileSync,
  rmSync,
  symlinkSync,
  existsSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { replaceGeneratedDirectory } from "../../tooling/build/generated-directory.mjs";
import prepareElectronDist from "../../tooling/packaging/prepare-electron-dist.mjs";

test("the Electron extraction hook rejects a redirected resource directory", async () => {
  const root = mkdtempSync(join(tmpdir(), "studio-archive-"));
  try {
    const appOutDir = join(root, "win-unpacked");
    const outside = join(root, "unrelated");
    mkdirSync(appOutDir);
    mkdirSync(outside);
    const archive = join(outside, "default_app.asar");
    writeFileSync(archive, "original");
    symlinkSync(
      outside,
      join(appOutDir, "resources"),
      process.platform === "win32" ? "junction" : "dir",
    );
    await assert.rejects(
      prepareElectronDist({
        outDir: root,
        appOutDir,
        electronPlatformName: "win32",
      }),
      /outside the Windows build/,
    );
    assert.equal(readFileSync(archive, "utf8"), "original");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test(
  "a running generated runtime is rejected before any installed file is removed",
  { skip: process.platform !== "win32" },
  async () => {
    const root = mkdtempSync(join(tmpdir(), "studio-generated-"));
    const source = join(root, "source");
    const destination = join(root, "installed");
    mkdirSync(source);
    mkdirSync(destination);
    writeFileSync(join(source, "replacement.txt"), "new runtime");
    writeFileSync(join(destination, "a-sentinel.txt"), "installed runtime");
    const executable = join(destination, "z-runtime.exe");
    copyFileSync(process.execPath, executable);
    const child = spawn(
      executable,
      ["-e", "process.stdout.write('ready'); setInterval(() => {}, 1000)"],
      { windowsHide: true },
    );
    try {
      await once(child.stdout, "data");
      assert.throws(() => replaceGeneratedDirectory(source, destination, root));
      assert.equal(
        readFileSync(join(destination, "a-sentinel.txt"), "utf8"),
        "installed runtime",
      );
    } finally {
      const closed = once(child, "close");
      child.kill();
      await closed;
      rmSync(root, { recursive: true, force: true });
    }
  },
);

test("a stopped runtime is replaced with the complete staged directory", () => {
  const root = mkdtempSync(join(tmpdir(), "studio-generated-"));
  try {
    const source = join(root, "source");
    const destination = join(root, "installed");
    mkdirSync(source);
    mkdirSync(destination);
    writeFileSync(join(destination, "version"), "old");
    writeFileSync(join(source, "version"), "new");
    replaceGeneratedDirectory(source, destination, root);
    assert.equal(readFileSync(join(destination, "version"), "utf8"), "new");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a parent link into a similarly named sibling cannot escape the allowed root", () => {
  const temporary = mkdtempSync(join(tmpdir(), "studio-generated-"));
  try {
    const root = join(temporary, "allowed");
    const outside = join(temporary, "allowed-sibling");
    const source = join(temporary, "source");
    mkdirSync(root);
    mkdirSync(outside);
    mkdirSync(source);
    writeFileSync(join(source, "version"), "new");
    symlinkSync(
      outside,
      join(root, "linked"),
      process.platform === "win32" ? "junction" : "dir",
    );
    assert.throws(
      () =>
        replaceGeneratedDirectory(source, join(root, "linked/runtime"), root),
      /outside/,
    );
    assert.equal(existsSync(join(outside, "runtime")), false);
  } finally {
    rmSync(temporary, { recursive: true, force: true });
  }
});
