import assert from "node:assert/strict";
import {
  mkdtemp,
  mkdir,
  readFile,
  rm,
  symlink,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import test from "node:test";

import { runDocumentationIndex } from "../../tooling/codegen/documentation-index.mjs";

async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), "zeek-documentation-"));
  t.after(async () => {
    const absolute = resolve(root);
    const temporary = resolve(tmpdir());
    assert.ok(
      absolute.startsWith(temporary + "/") ||
        absolute.startsWith(temporary + "\\"),
    );
    await rm(absolute, { recursive: true, force: true });
  });
  await mkdir(join(root, "docs"));
  return root;
}

async function document(root, path, title, status = "current", body = "") {
  const target = join(root, "docs", path);
  await mkdir(dirname(target), { recursive: true });
  await writeFile(
    target,
    `---\nstatus: ${status}\nreviewed: 2026-10-13\n---\n\n# ${title}\n\n${body}\n`,
  );
  return target;
}

test("bilingual catalogs reject missing translations and check both repository landing pages", async (t) => {
  const root = await fixture(t);
  await writeFile(join(root, "README.md"), "[Guide](docs/start.md)");
  await writeFile(join(root, "README.zh-CN.md"), "[Guide](docs/start.zh-CN.md)");
  await document(root, "start.md", "Start");
  await assert.rejects(runDocumentationIndex(root), /start.zh-CN.md/);
  await document(root, "start.zh-CN.md", "Localized guide");
  await runDocumentationIndex(root);
  const zh = await readFile(join(root, "docs/INDEX.zh-CN.md"), "utf8");
  assert.match(zh, /Localized guide/);
  assert.doesNotMatch(zh, /\[Start\]/);
  await writeFile(join(root, "README.zh-CN.md"), "![Image](absent.png)");
  await assert.rejects(runDocumentationIndex(root, { check: true }), /absent.png/);
});

test("expired documents appear only in the separate archive catalog", async (t) => {
  const root = await fixture(t);
  await document(root, "execution.md", "Execution policy");
  await document(
    root,
    "archive/history/modes.md",
    "Retired modes",
    "expired",
    "Expired. Read [execution](../../execution.md).",
  );
  const result = await runDocumentationIndex(root);
  assert.doesNotMatch(result.content, /Retired modes/);
  const archive = await readFile(join(root, "docs/archive/INDEX.md"), "utf8");
  assert.match(archive, /\[Retired modes\].*expired/);
  assert.equal(result.archiveCount, 1);
  assert.equal((await runDocumentationIndex(root, { check: true })).count, 1);
});

test("catalog groups every nested document with its title, status and review date", async (t) => {
  const root = await fixture(t);
  await document(root, "README.md", "Entry");
  await document(
    root,
    "archive/history/decisions.md",
    "Original choices",
    "historical",
  );
  await document(root, "roadmap/sandbox.md", "Sandbox plan", "planned");

  const result = await runDocumentationIndex(root);
  assert.equal(result.count, 2);
  const catalog = await readFile(join(root, "docs/INDEX.md"), "utf8");
  assert.doesNotMatch(catalog, /Original choices/);
  assert.match(catalog, /## roadmap/);
  assert.match(
    await readFile(join(root, "docs/archive/INDEX.md"), "utf8"),
    /\[Original choices\]\(history\/decisions\.md\).*historical.*2026-10-13.*[a-f0-9]{12}/,
  );
  assert.match(catalog, /\[Sandbox plan\]\(roadmap\/sandbox\.md\).*planned/);
  assert.doesNotMatch(catalog, /\]\(INDEX\.md\)/);
  assert.equal((await runDocumentationIndex(root, { check: true })).count, 2);
});

test("retired content cannot remain among current documentation", async (t) => {
  const root = await fixture(t);
  await document(
    root,
    "implementation/retired.md",
    "Old implementation",
    "expired",
  );
  await assert.rejects(runDocumentationIndex(root), /retired\.md.*archive/);
});

test("current implementation cannot be accidentally filed as archive evidence", async (t) => {
  const root = await fixture(t);
  await document(root, "archive/active.md", "Active implementation");
  await assert.rejects(runDocumentationIndex(root), /active\.md.*current/);
});

test("check also detects drift in archived sources", async (t) => {
  const root = await fixture(t);
  await document(root, "guide.md", "Guide");
  const path = await document(
    root,
    "archive/report.md",
    "Report",
    "historical",
    "Recorded result.",
  );
  await runDocumentationIndex(root);
  await writeFile(
    path,
    (await readFile(path, "utf8")).replace("Recorded", "Corrected"),
  );
  await assert.rejects(
    runDocumentationIndex(root, { check: true }),
    /index drift/,
  );
});

test("check reports changed source content and newly added documents", async (t) => {
  const root = await fixture(t);
  const source = await document(
    root,
    "guide.md",
    "Guide",
    "current",
    "Original text.",
  );
  await runDocumentationIndex(root);
  await writeFile(
    source,
    (await readFile(source, "utf8")).replace("Original", "Changed"),
  );
  await assert.rejects(
    runDocumentationIndex(root, { check: true }),
    /Documentation index drift/,
  );
  await runDocumentationIndex(root);
  await document(root, "new-topic.md", "New topic");
  await assert.rejects(
    runDocumentationIndex(root, { check: true }),
    /Documentation index drift/,
  );
});

test("CRLF-only source and catalog changes do not create drift", async (t) => {
  const root = await fixture(t);
  const source = await document(root, "guide.md", "Guide", "current", "Text.");
  await runDocumentationIndex(root);
  const catalogPath = join(root, "docs/INDEX.md");
  const before = await readFile(catalogPath, "utf8");
  await writeFile(
    source,
    (await readFile(source, "utf8")).replaceAll("\n", "\r\n"),
  );
  await writeFile(catalogPath, before.replaceAll("\n", "\r\n"));
  assert.equal((await runDocumentationIndex(root, { check: true })).count, 1);
  await runDocumentationIndex(root);
  assert.equal(await readFile(catalogPath, "utf8"), before);
});

test("missing relative Markdown targets identify the source document and target", async (t) => {
  const root = await fixture(t);
  await document(
    root,
    "nested/guide.md",
    "Guide",
    "current",
    "![Example](missing.png)",
  );
  await assert.rejects(
    runDocumentationIndex(root),
    (error) =>
      /nested\/guide\.md/.test(error.message) &&
      /missing\.png/.test(error.message),
  );
});

test("missing front matter status is rejected with the document path", async (t) => {
  const root = await fixture(t);
  await writeFile(
    join(root, "docs/guide.md"),
    "---\nreviewed: 2026-10-13\n---\n# Guide\n",
  );
  await assert.rejects(runDocumentationIndex(root), /guide\.md.*status/);
});

test("links accept existing files, directories and references while ignoring fenced examples", async (t) => {
  const root = await fixture(t);
  await mkdir(join(root, "source"));
  await writeFile(join(root, "source/a file.md"), "Source content.");
  await document(
    root,
    "guide.md",
    "Guide",
    "current",
    [
      '[Source](<../source/a file.md> "Readable title")',
      "[Directory](../source/)",
      "[Reference][source]",
      "[source]: ../source/a%20file.md#details",
      "[Web](https://example.com/)",
      "[Local](#details)",
      "```markdown",
      "[Missing example](absent.md)",
      "```",
    ].join("\n"),
  );
  assert.equal((await runDocumentationIndex(root)).count, 1);
  await document(root, "guide.md", "Guide", "current", "[missing]: absent.md");
  await assert.rejects(runDocumentationIndex(root), /guide\.md.*absent\.md/);
});

test("a retired heading in a different indexed article fails before updating catalogs", async (t) => {
  const root = await fixture(t);
  await document(
    root,
    "entry.md",
    "Guide",
    "current",
    "[Policy](archive/plan.md#boundaries)",
  );
  const page = await document(
    root,
    "archive/plan.md",
    "Plan",
    "expired",
    "## Boundaries",
  );
  await runDocumentationIndex(root);
  const index = join(root, "docs/archive/INDEX.md");
  const before = await readFile(index, "utf8");
  await writeFile(
    page,
    (await readFile(page, "utf8")).replace(
      "## Boundaries",
      "~~~md\n## Boundaries\n~~~",
    ),
  );
  await assert.rejects(
    runDocumentationIndex(root),
    /entry\.md.*plan\.md#boundaries.*section/,
  );
  assert.equal(await readFile(index, "utf8"), before);
});

test("indexed section links resolve encoded headings, duplicates and declared IDs", async (t) => {
  const root = await fixture(t);
  await document(
    root,
    "entry.md",
    "Guide",
    "current",
    "[copy](topic.md#1-%E6%A0%87%E9%A2%98-1)\n[reference]: topic.md#operation-id",
  );
  await document(
    root,
    "topic.md",
    "Topic",
    "current",
    '## 1. \u6807\u9898\n## 1. \u6807\u9898\n\n| <a id="operation-id"></a>Operation |',
  );
  assert.equal((await runDocumentationIndex(root)).count, 2);
});

test("repository traversal in a relative link is rejected", async (t) => {
  const root = await fixture(t);
  await document(
    root,
    "guide.md",
    "Guide",
    "current",
    "[Outside](../../outside.md)",
  );
  await assert.rejects(
    runDocumentationIndex(root),
    /guide\.md.*outside\.md.*outside repository/,
  );
});

test("directory symlinks are not traversed during inventory", async (t) => {
  const root = await fixture(t);
  const outsideDocs = join(root, "resources");
  await mkdir(outsideDocs);
  await writeFile(
    join(outsideDocs, "not-a-source.md"),
    "# Resource without metadata\n",
  );
  await symlink(
    outsideDocs,
    join(root, "docs/linked"),
    process.platform === "win32" ? "junction" : "dir",
  );
  await document(root, "guide.md", "Guide");
  assert.equal((await runDocumentationIndex(root)).count, 1);
});

test("the generated archive catalog cannot follow a directory symlink", async (t) => {
  const root = await fixture(t);
  const target = join(root, "archive-target");
  await mkdir(target);
  await document(root, "guide.md", "Guide");
  await symlink(
    target,
    join(root, "docs/archive"),
    process.platform === "win32" ? "junction" : "dir",
  );
  await assert.rejects(
    runDocumentationIndex(root),
    /archive.*real repository directory/,
  );
  await assert.rejects(readFile(join(target, "INDEX.md")), { code: "ENOENT" });
});
