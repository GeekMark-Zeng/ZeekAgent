import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { spawnSync } from "node:child_process";

const toolset = process.env.STUDIO_TEST_NSIS_DIR ?? process.env.ELECTRON_BUILDER_NSIS_DIR;

test("the installer can rename an installed Unicode file longer than MAX_PATH", {
  skip: process.platform !== "win32" || !toolset,
}, () => {
  const root = mkdtempSync(join(tmpdir(), "studio-nsis-"));
  try {
    const nested = join(root, "unicode-\u6d4b\u8bd5", ...Array(8).fill("long-installation-segment"));
    mkdirSync(nested, { recursive: true });
    const source = join(nested, "payload.bin"); const destination = join(nested, "moved.bin");
    assert.ok(source.length > 260);
    writeFileSync(source, "preserved payload");
    const executable = join(root, "probe.exe"); const script = join(root, "probe.nsi");
    writeFileSync(script, `\ufeffUnicode true
Name "Studio path probe"
OutFile "${executable}"
RequestExecutionLevel user
SilentInstall silent
!include "${resolve("apps/desktop/build-resources/installer.nsh")}"
!insertmacro customHeader
Section
  Rename "${source}" "${destination}"
  IfErrors 0 +3
    SetErrorLevel 42
    Quit
SectionEnd
`, "utf8");
    const nsis = resolve(toolset, "windows");
    const built = spawnSync(join(nsis, "makensis.exe"), ["/V2", script], {
      env: { ...process.env, NSISDIR: nsis },
      encoding: "utf8",
      windowsHide: true,
      timeout: 30000,
    });
    assert.equal(built.status, 0, built.stderr || built.stdout);
    const result = spawnSync(executable, ["/S"], { encoding: "utf8", windowsHide: true, timeout: 10000 });
    assert.equal(result.status, 0, "NSIS failed to rename the long installed path");
    assert.equal(readFileSync(destination, "utf8"), "preserved payload");
    assert.equal(existsSync(source), false);
  } finally { rmSync(root, { recursive: true, force: true }); }
});
