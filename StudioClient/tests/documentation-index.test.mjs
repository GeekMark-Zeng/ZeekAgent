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

import { runDocumentationIndex } from "../scripts/documentation-index.mjs";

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
  await mkdir(join(root, "Docs"));
  return root;
}

async function document(root, path, title, status = "current", body = "") {
  const target = join(root, "Docs", path);
  await mkdir(dirname(target), { recursive: true });
  await writeFile(
    target,
    `---\nstatus: ${status}\nreviewed: 2026-10-13\n---\n\n# ${title}\n\n${body}\n`,
  );
  return target;
}

test("expired design documents stay indexed with a current replacement", async (t) => {
  const root = await fixture(t);
  await document(root, "execution.md", "Execution policy");
  await document(
    root,
    "history/modes.md",
    "Retired modes",
    "expired",
    "Expired. Read [execution](../execution.md).",
  );
  const result = await runDocumentationIndex(root);
  assert.match(result.content, /\[Retired modes\].*expired/);
  assert.equal((await runDocumentationIndex(root, { check: true })).count, 2);
});

test("catalog groups every nested document with its title, status and review date", async (t) => {
  const root = await fixture(t);
  await document(root, "README.md", "Entry");
  await document(
    root,
    "history/decisions.md",
    "Original choices",
    "historical",
  );
  await document(root, "roadmap/sandbox.md", "Sandbox plan", "planned");

  const result = await runDocumentationIndex(root);
  assert.equal(result.count, 3);
  const catalog = await readFile(join(root, "Docs/INDEX.md"), "utf8");
  assert.match(catalog, /## history/);
  assert.match(catalog, /## roadmap/);
  assert.match(
    catalog,
    /\[Original choices\]\(history\/decisions\.md\).*historical.*2026-10-13.*[a-f0-9]{12}/,
  );
  assert.match(catalog, /\[Sandbox plan\]\(roadmap\/sandbox\.md\).*planned/);
  assert.doesNotMatch(catalog, /\]\(INDEX\.md\)/);
  assert.equal((await runDocumentationIndex(root, { check: true })).count, 3);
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
  const catalogPath = join(root, "Docs/INDEX.md");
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
    join(root, "Docs/guide.md"),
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
    join(root, "Docs/linked"),
    process.platform === "win32" ? "junction" : "dir",
  );
  await document(root, "guide.md", "Guide");
  assert.equal((await runDocumentationIndex(root)).count, 1);
});
