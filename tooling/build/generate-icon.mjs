import { mkdir, readFile, writeFile } from "node:fs/promises";
import sharp from "sharp";

const mark = JSON.parse(
  await readFile(new URL("../../packages/design-system/brand/mark.json", import.meta.url), "utf8"),
);
const gradient = Object.entries(mark.gradient)
  .map(([key, value]) => `${key}="${value}"`)
  .join(" ");
const stops = mark.stops
  .map((stop) => `<stop offset="${stop.offset}" stop-color="${stop.color}"/>`)
  .join("");
const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="${mark.viewBox}" fill="none"><title>${mark.name}</title><defs><linearGradient id="zeekGrad" ${gradient}>${stops}</linearGradient></defs><path d="${mark.outline.path}" stroke="url(#zeekGrad)" stroke-width="${mark.outline.width}" stroke-linecap="${mark.outline.linecap}" stroke-linejoin="${mark.outline.linejoin}"/><path d="${mark.accent.path}" fill="${mark.accent.color}"/></svg>\n`;

for (const path of ["../../apps/desktop/build-resources/", "../../apps/studio/public/"])
  await mkdir(new URL(path, import.meta.url), { recursive: true });
await writeFile(new URL("../../apps/desktop/build-resources/source.svg", import.meta.url), svg);
await writeFile(new URL("../../apps/studio/public/brand.svg", import.meta.url), svg);
const sizes = [16, 24, 32, 48, 64, 128, 256];
const images = await Promise.all(
  sizes.map((size) =>
    sharp(Buffer.from(svg)).resize(size, size).png().toBuffer(),
  ),
);
const header = Buffer.alloc(6 + sizes.length * 16);
header.writeUInt16LE(1, 2);
header.writeUInt16LE(sizes.length, 4);
let offset = header.length;
for (let index = 0; index < sizes.length; index++) {
  const entry = 6 + index * 16;
  header[entry] = sizes[index] % 256;
  header[entry + 1] = sizes[index] % 256;
  header.writeUInt16LE(1, entry + 4);
  header.writeUInt16LE(32, entry + 6);
  header.writeUInt32LE(images[index].length, entry + 8);
  header.writeUInt32LE(offset, entry + 12);
  offset += images[index].length;
}
await writeFile(
  new URL("../../apps/desktop/build-resources/icon.ico", import.meta.url),
  Buffer.concat([header, ...images]),
);
await writeFile(
  new URL("../../apps/desktop/build-resources/icon.png", import.meta.url),
  await sharp(Buffer.from(svg)).png().toBuffer(),
);
