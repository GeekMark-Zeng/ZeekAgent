import { realpath, unlink } from "node:fs/promises";
import { join, resolve } from "node:path";

// electronDist uses an unpacked distribution. Builder leaves its demo app in
// place unless it downloaded Electron itself. Exclude it before hashing ASARs.
export default async function prepareElectronDist({
  appOutDir,
  outDir,
  electronPlatformName,
}) {
  if (electronPlatformName !== "win32") return;
  const resources = await realpath(join(appOutDir, "resources"));
  const expected = resolve(await realpath(outDir), "win-unpacked", "resources");
  if (resources !== expected)
    throw new Error("Refusing to modify resources outside the Windows build.");
  try {
    await unlink(join(resources, "default_app.asar"));
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
}
