import { mkdir, readFile, writeFile } from "node:fs/promises";

const mark = JSON.parse(
  await readFile(new URL("../src/brand/mark.json", import.meta.url), "utf8"),
);
const gradient = Object.entries(mark.gradient)
  .map(([key, value]) => `${key}="${value}"`)
  .join(" ");
const stops = mark.stops
  .map((stop) => `<stop offset="${stop.offset}" stop-color="${stop.color}"/>`)
  .join("");
const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="${mark.viewBox}" fill="none"><title>${mark.name}</title><defs><linearGradient id="zeekGrad" ${gradient}>${stops}</linearGradient></defs><path d="${mark.outline.path}" stroke="url(#zeekGrad)" stroke-width="${mark.outline.width}" stroke-linecap="${mark.outline.linecap}" stroke-linejoin="${mark.outline.linejoin}"/><path d="${mark.accent.path}" fill="${mark.accent.color}"/></svg>\n`;

for (const path of ["../src-tauri/icons/", "../public/"])
  await mkdir(new URL(path, import.meta.url), { recursive: true });
await writeFile(new URL("../src-tauri/icons/source.svg", import.meta.url), svg);
await writeFile(new URL("../public/brand.svg", import.meta.url), svg);
