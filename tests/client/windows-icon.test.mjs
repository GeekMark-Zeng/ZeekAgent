import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parse } from "yaml";

test("the built Windows executable contains every image from the configured ICO", () => {
  const root = new URL("../../", import.meta.url);
  const config = parse(readFileSync(new URL("electron-builder.yml", root), "utf8"));
  const path = config.win.icon;
  assert.ok(path, "The Windows bundle must configure an ICO.");
  const icon = readFileSync(new URL(path, root));
  assert.equal(icon.readUInt16LE(0), 0);
  assert.equal(icon.readUInt16LE(2), 1);
  const count = icon.readUInt16LE(4);
  assert.ok(count > 0, "The ICO must contain at least one image.");
  const executable = readFileSync(
    new URL(`${config.directories.output}/win-unpacked/zeekagent-studio.exe`, root),
  );
  for (let index = 0; index < count; index++) {
    const entry = 6 + index * 16;
    const width = icon[entry] || 256;
    const height = icon[entry + 1] || 256;
    const length = icon.readUInt32LE(entry + 8);
    const offset = icon.readUInt32LE(entry + 12);
    assert.ok(
      length > 0 && offset + length <= icon.length,
      "The ICO image must be complete.",
    );
    assert.ok(
      executable.includes(icon.subarray(offset, offset + length)),
      `${width}x${height} icon is missing from the executable. Rebuild the Windows resources after changing the ICO.`,
    );
  }
});
