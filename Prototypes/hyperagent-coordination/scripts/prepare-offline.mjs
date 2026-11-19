import { mkdir, readFile, writeFile } from "node:fs/promises";

// Vite emits a single entry, stylesheet, and brand asset for this demo.
const client = new URL("../dist/client/", import.meta.url);
const offline = new URL("../dist/offline/", import.meta.url);
const html = await readFile(new URL("index.html", client), "utf8");
const script = html.match(/<script\b[^>]*\bsrc="([^"]+)"[^>]*><\/script>/);
const styles = html.match(/<link\b[^>]*\brel="stylesheet"[^>]*\bhref="([^"]+)"[^>]*>/);
const icon = html.match(/<link\b[^>]*\brel="icon"[^>]*\bhref="([^"]+)"[^>]*>/);
if (!script || !styles || !icon) throw new Error("The preview entry is missing a required asset.");

function asset(url) {
  if (!/^\/assets\/[\w.-]+$/.test(url)) throw new Error("Expected a local built asset.");
  return new URL(url.slice(1), client);
}

const [bundle, css, brand] = await Promise.all([
  readFile(asset(script[1]), "utf8"),
  readFile(asset(styles[1]), "utf8"),
  readFile(asset(icon[1])),
]);
const embeddedBrand = "data:image/svg+xml;base64," + brand.toString("base64");
const embeddedBundle = bundle.replaceAll(icon[1], embeddedBrand).replace(/<\/script/gi, "<\\/script");
const document = html
  .replace(icon[0], () => icon[0].replace(icon[1], embeddedBrand))
  .replace(styles[0], () => `<style>${css}</style>`)
  .replace(script[0], () => `<script type="module">${embeddedBundle}</script>`);
await mkdir(offline, { recursive: true });
await writeFile(new URL("index.html", offline), document);
console.log("Prepared standalone offline demo: dist/offline/index.html");
