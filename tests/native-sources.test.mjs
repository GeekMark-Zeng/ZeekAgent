import { execFileSync } from "node:child_process";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";
import { root } from "../tooling/layout.mjs";

// Include staged and new files while excluding machine-local package caches.
// Release archives can run the same test without their original Git metadata.
function files(folder = "") {
  const entries = readdirSync(join(root, folder), { withFileTypes: true });
  if (!folder && entries.some(file => file.name === ".git")) {
    const output = execFileSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], {
      cwd: root, encoding: "utf8", maxBuffer: 8 * 1024 * 1024, windowsHide: true,
    });
    return output.split("\0").filter(Boolean);
  }
  const ignored = new Set([".dev", ".npm-cache", ".venv", "dist", "dist-desktop", "desktop-resources", "target"]);
  return entries.flatMap(entry => {
    if ((!folder && ignored.has(entry.name)) || entry.name === "node_modules" || entry.isSymbolicLink()) return [];
    const file = folder ? folder + "/" + entry.name : entry.name;
    return entry.isDirectory() ? files(file) : [file];
  });
}

const inventory = files();

test("the source and test trees contain no interpreter projects, scripts or compiled modules", () => {
  const retired = /(?:^|\/)(?:pyproject\.toml|uv\.lock|\.python-version|py\.typed|[^/]+\.(?:py[cwdi]?|pyx|whl|ipynb))$/i;
  assert.deepEqual(inventory.filter(path => retired.test(path)), []);
});

test("fixtures and helpers do not embed executable snippets from the retired service", () => {
  // A parser, path fixture or protocol value for an external project is valid.
  const markers = [
    /\bdef [a-zA-Z_]\w*\([^)]{0,256}\)\s*:/,
    /\bfrom [a-zA-Z_][\w.]* import /,
    /\bimport (?:sys|unittest|pytest|sqlite3|argparse)\b/,
    /\bclass\s+[a-zA-Z_]\w*\(unittest\.TestCase\)\s*:/,
    /__name__\s*==|#![^\n]{0,80}\bpython[0-9.]*\b/i,
  ];
  const hits = inventory.filter(file => {
    if (!/\.(?:[mc]?[jt]sx?|rs|sql|toml|ps1|sh|ya?ml|json|txt|html)$/i.test(file)) return false;
    const body = readFileSync(join(root, file), "utf8");
    return markers.some(pattern => pattern.test(body));
  });
  assert.deepEqual(hits, []);
});

test("the handbook and embedded help describe the native architecture", () => {
  const legacyStack = /\b(?:python(?:\d+(?:\.\d+)*)?|langchain|langgraph|pytest|sqlalchemy|pydantic|uvicorn|fastapi)\b/i;
  const retiredFiles = /\b(?:pyproject\.toml|uv\.lock|site-packages)\b|npm run fixtures:|\.venv\b|\.py[co]?\b/i;
  const hits = inventory.filter(file =>
    (/\.md$/i.test(file) || file.startsWith("docs/") && /\.(?:ya?ml|json)$/i.test(file)) &&
    !file.endsWith("/LICENSE.md") && outOfDate(file));
  function outOfDate(file) {
    const body = readFileSync(join(root, file), "utf8");
    return legacyStack.test(body) || retiredFiles.test(body);
  }
  assert.deepEqual(hits, []);
});
