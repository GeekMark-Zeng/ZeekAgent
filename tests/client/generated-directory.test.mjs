import { test } from "node:test";
import assert from "node:assert/strict";
import {
  mkdtempSync,
  mkdirSync,
  copyFileSync,
  cpSync,
  readFileSync,
  renameSync,
  writeFileSync,
  rmSync,
  symlinkSync,
  existsSync,
  statSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { replaceGeneratedDirectory, recoverGeneratedDirectory } from "../../tooling/build/generated-directory.mjs";
import prepareElectronDist from "../../tooling/packaging/prepare-electron-dist.mjs";
import { checkStudioUpdate } from "../../tooling/packaging/native-runtime.mjs";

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

function generatedRelease(run) {
  const root = mkdtempSync(join(tmpdir(), "studio-release-"));
  try {
    const source = join(root, "stage");
    const destination = join(root, "core-runtime");
    mkdirSync(source);
    mkdirSync(destination);
    writeFileSync(join(source, "version"), "new");
    writeFileSync(join(destination, "version"), "old");
    const original = statSync(join(destination, "version"), { bigint: true });
    run({ root, source, destination });
    assert.equal(statSync(join(destination, "version"), { bigint: true }).ino, original.ino);
    assert.equal(readFileSync(join(destination, "version"), "utf8"), "old");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

test("an uncompleted cutover prevents changing the installed program identity", () => {
  generatedRelease(({ root, source, destination }) => {
    assert.throws(() => replaceGeneratedDirectory(source, destination, root, {
      beforeSwap: () => { throw new Error("cutover observation pending"); },
    }), /cutover observation/);
  });
});

test("a failed post-install check restores the original runtime", () => {
  generatedRelease(({ root, source, destination }) => {
    assert.throws(() => replaceGeneratedDirectory(source, destination, root, {
      verifyInstalled: (runtime) => {
        assert.equal(readFileSync(join(runtime, "version"), "utf8"), "new");
        throw new Error("installed receipt mismatch");
      },
    }), /receipt mismatch/);
  });
});

test("a terminated publication recovers the original directory before another build can run", () => {
  generatedRelease(({ root, source, destination }) => {
    const halt = [
      'import {replaceGeneratedDirectory} from "./tooling/build/generated-directory.mjs";',
      "const [source, destination, root] = process.argv.slice(1);",
      "replaceGeneratedDirectory(source, destination, root, { verifyInstalled: () => process.exit(17) });",
    ].join("\n");
    const child = spawnSync(
      process.execPath,
      ["--input-type=module", "--eval", halt, source, destination, root],
      { timeout: 30000, windowsHide: true },
    );
    assert.equal(child.status, 17);
    assert.equal(readFileSync(join(destination, "version"), "utf8"), "new");
    assert.equal(recoverGeneratedDirectory(destination, root), true);
    assert.equal(recoverGeneratedDirectory(destination, root), false);
  });
});

test("recovery cannot interpret a linked transaction directory", () => {
  generatedRelease(({ root, source, destination }) => {
    symlinkSync(source, destination + ".swap", process.platform === "win32" ? "junction" : "dir");
    assert.throws(() => recoverGeneratedDirectory(destination, root), /ordinary directory/);
    assert.equal(readFileSync(join(source, "version"), "utf8"), "new");
  });
});

test(
  "a real observation pins the installed service during refresh, including a nondefault Studio profile",
  { skip: process.platform !== "win32" || process.env.STUDIO_LEGACY_FIXTURES !== "1" },
  () => {
    const base = resolve(".dev/studio-client/tmp");
    mkdirSync(base, { recursive: true });
    const root = mkdtempSync(join(base, "studio-update-"));
    const installed = join(root, "core-runtime");
    const staging = join(root, "staging");
    const native = resolve(process.env.ZEEK_TEST_NATIVE_RUNTIME || "desktop-resources/core-runtime");
    const home = join(root, "dev.zeekagent.studio");
    const logical = join(home, "core-dev");
    const target = logical + ".native";
    const legacy = join(home, "prior-writer.exe");
    const run = (file, args) => {
      const out = spawnSync(file, args, { windowsHide: true, timeout: 60000, encoding: "utf8" });
      assert.equal(out.status, 0, out.stderr);
      return out.stdout;
    };
    try {
      // A Studio deployment is the complete sealed image, including the
      // browser SDK. A pair of bare executables cannot be bound as a release.
      for (const directory of [installed, staging]) {
        cpSync(native, directory, { recursive: true, force: false, errorOnExist: true });
      }
      const command = (...args) =>
        JSON.parse(run(join(staging, "zeekagent-migrate.exe"), [...args, "--target", target]));
      run(process.execPath, [
        "tests/compatibility/rust_history/fixture.mjs", home, "cutover", join(staging, "zeekagent-migrate.exe"),
      ]);
      renameSync(join(home, "profile"), logical);
      const original = join(installed, "zeekagent-server.exe");
      const fileId = () => statSync(original, { bigint: true }).ino;
      const before = fileId();
      const imported = command("import", "--package", join(home, "package"), "--manifest-sha256",
        readFileSync(join(home, "transfer.sha256"), "utf8").trim());
      const pair = command(
        "cutover-prepare", "--source", logical, "--backup-copy", join(home, "cold.db"),
        "--legacy-program", legacy, "--service-program", original,
        "--review-sha256", imported.review_sha256, "--operator", "update_fixture",
      );
      const next = (verb) => command(verb, "--binding-sha256", pair.binding_sha256);
      next("cutover-verify");
      next("cutover-activate");
      const deploy = (env) => replaceGeneratedDirectory(staging, installed, root, {
        beforeSwap: () => checkStudioUpdate(staging, installed, env),
      });
      const other = join(root, "other");
      mkdirSync(other);
      for (const env of [
        { LOCALAPPDATA: root, STUDIO_PROFILE_DIR: other },
        { LOCALAPPDATA: other, STUDIO_PROFILE_DIR: home },
      ]) {
        assert.throws(() => deploy(env), /offline cutover/);
        assert.equal(fileId(), before);
      }
      next("cutover-complete");
      deploy({ LOCALAPPDATA: root });
      assert.notEqual(fileId(), before);
      assert.deepEqual(readFileSync(join(logical, "zeek.db")), readFileSync(join(home, "cold.db")));
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  },
);
