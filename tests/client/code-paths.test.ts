import { expect, it } from "vitest";
import { highlightCode, highlightFile, highlightFileLines, languageForPath } from "../../apps/studio/src/code-format";

it.each([
  ["src/APP.MTS", "typescript"],
  ["src/app.cjs", "javascript"],
  ["src/model.pyi", "python"],
  ["native/header.h", "c"],
  ["native/header.hpp", "cpp"],
  ["Project.csproj", "xml"],
  ["controls/View.axaml", "xml"],
  ["component.vue", "xml"],
  ["Dockerfile", "dockerfile"],
  ["Dockerfile.dev", "dockerfile"],
  ["build/Makefile", "makefile"],
  ["settings.toml", "ini"],
  [".gitconfig", "ini"],
  ["tools/build.ps1", "powershell"],
  ["tools/setup.cmd", "dos"],
  ["client/widget.dart", "dart"],
  ["rules.proto", "protobuf"],
  ["src/data.rs", "rust"],
  ["README.md", "markdown"],
  ["blob.unknown", "plaintext"],
  ["src/constructor", "plaintext"],
  ["data.__proto__", "plaintext"],
])("identifies the syntax of %s", (path, expected) => {
  expect(languageForPath(path)).toBe(expected);
});

it("keeps unknown source syntax escaped as plain text", () => {
  expect(highlightCode("<script>alert(1)</script>", languageForPath("blob.unknown")))
    .toBe("&lt;script&gt;alert(1)&lt;/script&gt;");
});

it.each([
  ["build.ps1", 'param([string] $Name)\nWrite-Host "Hello $Name"'],
  ["Dockerfile", "FROM node:22\nWORKDIR /app\nCOPY . ."],
  ["widget.dart", "class Widget { final int count = 42; }"],
  ["messages.proto", 'syntax = "proto3";\nmessage User { string name = 1; }'],
])("loads syntax highlighting for %s beyond the common language bundle", async (path, source) => {
  expect(await highlightFile(source, path)).toMatch(/class="hljs-/);
});

it("keeps multiline comment tokens balanced and escapes source in separately rendered rows", async () => {
  const rows = await highlightFileLines("/* first\n<script>second</script>\n*/\nconst value = 1;", "app.js");
  expect(rows).toHaveLength(4);
  expect(rows[1]).toBe('<span class="hljs-comment">&lt;script&gt;second&lt;/script&gt;</span>');
  expect(rows[2]).toBe('<span class="hljs-comment">*/</span>');
  expect(rows[3]).toContain('<span class="hljs-keyword">const</span>');
  for (const row of rows) {
    expect((row.match(/<span /g) || []).length).toBe((row.match(/<\/span>/g) || []).length);
  }
});
