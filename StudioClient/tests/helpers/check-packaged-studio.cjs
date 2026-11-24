const fs = require("node:fs/promises");
const path = require("node:path");

// Electron's fs reads the ASAR directly so this checks exactly the bytes that ship.
async function checkPackagedStudio(studio, shipped) {
  const files = ["dist-desktop/main.cjs", "dist-desktop/preload.cjs"];
  async function collect(folder) {
    for (const entry of await fs.readdir(path.join(shipped, folder), { withFileTypes: true })) {
      const name = path.posix.join(folder, entry.name);
      if (entry.isDirectory()) await collect(name);
      else files.push(name);
    }
  }
  await collect("dist");
  for (const name of files) {
    const [built, packed] = await Promise.all([
      fs.readFile(path.join(studio, name)),
      fs.readFile(path.join(shipped, name)),
    ]);
    if (!built.equals(packed)) throw Error("Studio differs from the packaged application: " + name);
  }
  return files.length;
}

module.exports = { checkPackagedStudio };
