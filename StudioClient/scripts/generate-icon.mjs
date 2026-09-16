import { mkdir, readFile, writeFile } from "node:fs/promises";

const mark = JSON.parse(
  await readFile(new URL("../src/brand/mark.json", import.meta.url), "utf8"),
);
const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="${mark.viewBox}" fill="${mark.color}"><title>${mark.name}</title><path fill-rule="evenodd" d="${mark.path}"/></svg>\n`;

for (const path of ["../src-tauri/icons/", "../public/"])
  await mkdir(new URL(path, import.meta.url), { recursive: true });
await writeFile(new URL("../src-tauri/icons/source.svg", import.meta.url), svg);
await writeFile(new URL("../public/brand.svg", import.meta.url), svg);
