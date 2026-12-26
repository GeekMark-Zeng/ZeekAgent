import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { spawnSync } from "node:child_process";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";

const toolset =
  process.env.STUDIO_TEST_NSIS_DIR ?? process.env.ELECTRON_BUILDER_NSIS_DIR;
const guard =
  process.env.STUDIO_TEST_INSTALL_HELPER ??
  resolve("desktop-resources/core-runtime/zeekagent-migrate.exe");
const macros = resolve("apps/desktop/build-resources/installer.nsh");

// Exercise the same hidden preflight section and uninstall hook as the installer.
// Neither driver has an instruction to install, uninstall or touch the registry.
// Its only action after the guard is to record that replacement was reached.
describe(
  "Studio runtime replacement",
  { skip: process.platform !== "win32" || !toolset },
  () => {
    let root;
    const run = (file, args, env = {}) =>
      spawnSync(file, args, {
        cwd: root,
        env: { ...process.env, ...env },
        windowsHide: true,
        encoding: "utf8",
        timeout: 30_000,
      });

    function build(kind) {
      const uninstall = kind === "uninstall";
      const compiler = join(toolset, "windows");
      const script = join(root, kind + ".nsi");
      const entry = join(root, kind + ".exe");
      const generator = join(root, "generator.exe");
      // Substitute only registry reads with values scoped to the child process.
      const shim = join(root, "preflight.nsh");
      const embedded = readFileSync(macros, "utf8").replace(
        /ReadRegStr \$R6 \$\{HIVE\} "(\$\{[A-Z_\d]+\})" (?:InstallLocation|UninstallString)/g,
        'ReadEnvStr $R6 "TEST_${HIVE}_$1"',
      );
      assert.doesNotMatch(embedded, /\bReadRegStr\b/);
      writeFileSync(shim, embedded);
      const template = readFileSync(
        "node_modules/app-builder-lib/templates/nsis/include/installUtil.nsh",
        "utf8",
      );
      const parser = ["GetInQuotes", "GetFileParent"]
        .map((name) => {
          const start = template.indexOf("Function " + name);
          assert.notEqual(start, -1);
          return (
            template.slice(start, template.indexOf("FunctionEnd", start)) +
            "FunctionEnd"
          );
        })
        .join("\n");
      const emit = `
  ReadEnvStr $0 "TEST_GUARD_WINDOW"
  StrCmp $0 "1" 0 +6
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Global\\dev.zeekagent.studio.ReplacingRuntime.v1") p.r1'
    StrCmp $1 0 0 +3
      SetErrorLevel 74
      Quit
    System::Call 'kernel32::CloseHandle(p r1)'
  FileOpen $0 "$EXEDIR\\$runName.reached" w
  FileWrite $0 "reached"
  FileClose $0
  SetErrorLevel 0`;
      writeFileSync(
        script,
        `\ufeffUnicode true
Name "Studio guard probe"
OutFile "${uninstall ? generator : entry}"
RequestExecutionLevel user
SilentInstall silent
SilentUnInstall silent
!define PROJECT_DIR "${root}"
!define INSTALL_MODE_PER_ALL_USERS_REQUIRED
!define INSTALL_REGISTRY_KEY "Install"
!define UNINSTALL_REGISTRY_KEY "Uninstall"
!define UNINSTALL_REGISTRY_KEY_2 "Fallback"
${uninstall ? "!define BUILD_UNINSTALLER" : ""}
!include WordFunc.nsh
!include LogicLib.nsh
!include FileFunc.nsh
Var perUserInstallationFolder
Var perMachineInstallationFolder
Var installMode
Var runName
!include "${shim}"
${uninstall ? "" : parser}
!insertmacro customHeader
Function ${uninstall ? "un" : ""}.onInit
  ReadEnvStr $INSTDIR "TEST_DESTINATION"
  ReadEnvStr $perUserInstallationFolder "TEST_PREVIOUS"
  StrCpy $perMachineInstallationFolder ""
  StrCpy $installMode "CurrentUser"
  ReadEnvStr $runName "TEST_SAMPLE"
  ReadEnvStr $0 "TEST_ACTIVE_PAIR"
  StrCmp $0 "1" 0 +2
    System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Global\\dev.zeekagent.studio.RegisteringRuntime.v1") p.r1'
FunctionEnd
Section
${uninstall ? '  WriteUninstaller "' + entry + '"' : emit}
SectionEnd
${
  uninstall
    ? `Section "Uninstall"
  !ifmacrodef customUnInstall
    !insertmacro customUnInstall
  !endif
${emit}
SectionEnd`
    : ""
}
`,
        "utf8",
      );
      const compiled = run(join(compiler, "makensis.exe"), ["/V2", script], {
        NSISDIR: compiler,
      });
      assert.equal(compiled.status, 0, compiled.stderr || compiled.stdout);
      if (uninstall) assert.equal(run(generator, ["/S"]).status, 0);
      assert.ok(existsSync(entry));
    }

    before(() => {
      root = mkdtempSync(join(tmpdir(), "studio-maintenance-"));
      const resources = join(root, "desktop-resources", "core-runtime");
      mkdirSync(resources, { recursive: true });
      copyFileSync(guard, join(resources, "zeekagent-migrate.exe"));
      build("install");
      build("uninstall");
    });
    after(() => {
      if (root) rmSync(root, { recursive: true, force: true, maxRetries: 4 });
    });

    function exercise(
      id,
      {
        previous = false,
        uninstall = false,
        custom = false,
        clean = false,
        overlap = false,
        native = false,
        fallback = false,
        machine = false,
        retained = false,
        competing = false,
        window = false,
      } = {},
    ) {
      const local = join(root, id, "local data");
      const home = custom
        ? join(root, id, "custom")
        : join(local, "dev.zeekagent.studio");
      const target = overlap ? home : join(root, id, "Studio \u5b89\u88c5");
      const runtime = join(target, "resources", "core-runtime");
      const database = join(home, custom ? "core-dev" : "core", "zeek.db");
      mkdirSync(local, { recursive: true });
      if (!clean) {
        mkdirSync(dirname(database), { recursive: true });
        writeFileSync(database, "historical fixture");
        mkdirSync(runtime, { recursive: true });
        writeFileSync(join(runtime, "python.exe"), "original program");
        writeFileSync(
          join(runtime, "zeekagent-migrate.exe"),
          "never execute a file from the old installation",
        );
      }
      if (native) {
        mkdirSync(runtime, { recursive: true });
        writeFileSync(join(runtime, "zeekagent-migrate.exe"), "not executable");
      }
      if (retained) {
        const inside = join(target, "profiles", "previous", "core");
        mkdirSync(inside, { recursive: true });
        writeFileSync(join(inside, "native.sqlite3"), "retained");
      }
      const entry = join(root, (uninstall ? "uninstall" : "install") + ".exe");
      const result = run(entry, uninstall ? ["/S", "_?=" + root] : ["/S"], {
        TEST_SAMPLE: id,
        TEST_ACTIVE_PAIR: competing ? "1" : "0",
        TEST_GUARD_WINDOW: window ? "1" : "0",
        TEST_DESTINATION: previous ? join(root, id, "fresh") : target,
        TEST_PREVIOUS: previous && !fallback ? target : "",
        TEST_HKCU_Install: machine
          ? join(root, id, "current-user")
          : previous && !fallback
            ? target
            : "",
        TEST_HKLM_Install: machine ? target : "",
        TEST_HKCU_Fallback: fallback
          ? `"${target}\\Uninstall Studio.exe" /currentuser`
          : "",
        LOCALAPPDATA: local,
        APPDATA: join(root, id, "roaming"),
        STUDIO_PROFILE_DIR: custom ? home : "",
      });
      assert.equal(result.error, undefined);
      const allowed = clean && !overlap && !retained && !competing;
      assert.equal(result.status, allowed ? 0 : 73);
      assert.equal(existsSync(join(root, id + ".reached")), allowed);
      if (!clean) {
        assert.equal(readFileSync(database, "utf8"), "historical fixture");
        assert.equal(
          readFileSync(join(runtime, "python.exe"), "utf8"),
          "original program",
        );
      }
    }

    test("permits a fresh installation with no previous directories", () =>
      exercise("new", { clean: true }));
    test("uses only its embedded helper on a normal upgrade", () =>
      exercise("update", { clean: true, native: true }));
    test("keeps a default legacy writer when replacing the same path", () =>
      exercise("existing"));
    test("checks the registered location when the selected directory changed", () =>
      exercise("relocate", { previous: true, custom: true }));
    test("checks a previous uninstaller recorded only under the legacy key", () =>
      exercise("old-key", { previous: true, fallback: true }));
    test("keeps machine-wide installs during a silent update with two registrations", () =>
      exercise("machine", { machine: true, previous: true }));
    test("protects a private profile under a former installation without the original environment", () =>
      exercise("nested", { clean: true, retained: true, uninstall: true }));
    test("rejects a destination overlapping even an empty Studio home", () =>
      exercise("data", { clean: true, overlap: true }));
    test("checks the original application before the uninstaller deletes it", () =>
      exercise("old", { uninstall: true }));
    test("blocks a new installation while a runtime registration is in flight", () =>
      exercise("during", { clean: true, competing: true }));
    test("holds the updater barrier until replacement starts", () =>
      exercise("window", { clean: true, window: true }));
    test("permits an unrelated uninstall", () =>
      exercise("free", { clean: true, uninstall: true }));
  },
);
