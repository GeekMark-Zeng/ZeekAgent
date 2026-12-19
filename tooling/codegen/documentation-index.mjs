import { createHash } from "node:crypto";
import {
  lstat,
  mkdir,
  readFile,
  readdir,
  realpath,
  writeFile,
} from "node:fs/promises";
import { dirname, isAbsolute, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const statuses = new Set(["current", "historical", "planned", "expired"]);
const repository = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const normalize = (value) =>
  value.replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n");
const portable = (value) => value.split(sep).join("/");

function inside(root, target) {
  const path = relative(root, target);
  return (
    path === "" ||
    (!isAbsolute(path) && path !== ".." && !path.startsWith(`..${sep}`))
  );
}

function withoutExamples(source, stripInline = true) {
  let fence;
  const text = source
    .split("\n")
    .map((line) => {
      const marker = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
      if (fence) {
        if (
          marker &&
          marker[1][0] === fence[0] &&
          marker[1].length >= fence.length &&
          !marker[2].trim()
        ) {
          fence = undefined;
        }
        return "";
      }
      if (marker) {
        fence = marker[1];
        return "";
      }
      return line;
    })
    .join("\n");
  return stripInline ? text.replace(/(`+)[\s\S]*?\1/g, "") : text;
}

function metadata(source, path) {
  const block = source.match(/^---\n([\s\S]*?)\n---(?:\n|$)/);
  const values = Object.fromEntries(
    (block?.[1] ?? "").split("\n").flatMap((line) => {
      const entry = line.match(/^([a-z_]+):\s*(.*?)\s*$/);
      return entry
        ? [[entry[1], entry[2].replace(/^(['"])(.*)\1$/, "$2")]]
        : [];
    }),
  );
  if (!statuses.has(values.status)) {
    throw new Error(
      `${path}: front matter status must be current, historical, planned or expired.`,
    );
  }
  const date = values.reviewed;
  const instant = new Date(`${date}T00:00:00Z`);
  if (
    !/^\d{4}-\d{2}-\d{2}$/.test(date ?? "") ||
    Number.isNaN(instant.valueOf()) ||
    instant.toISOString().slice(0, 10) !== date
  ) {
    throw new Error(
      `${path}: front matter reviewed must be a valid YYYY-MM-DD date.`,
    );
  }
  const title =
    withoutExamples(source.slice(block[0].length), false).match(
      /^#\s+(.+?)\s*#*\s*$/m,
    )?.[1] ?? values.title;
  if (!title?.trim())
    throw new Error(
      `${path}: a document H1 or front matter title is required.`,
    );
  return { title: title.trim(), status: values.status, reviewed: date };
}

async function inventory(root, directory, files = []) {
  const info = await lstat(directory);
  if (info.isSymbolicLink()) return files;
  if (!inside(root, await realpath(directory)))
    throw new Error(
      `Documentation directory is outside repository: ${directory}`,
    );
  for (const entry of (await readdir(directory, { withFileTypes: true })).sort(
    (a, b) => a.name.localeCompare(b.name, "en"),
  )) {
    if (entry.isSymbolicLink()) continue;
    const path = resolve(directory, entry.name);
    if (entry.isDirectory()) await inventory(root, path, files);
    else if (
      entry.isFile() &&
      entry.name.endsWith(".md") &&
      path !== resolve(root, "docs/INDEX.md") &&
      path !== resolve(root, "docs/INDEX.zh-CN.md") &&
      path !== resolve(root, "docs/archive/INDEX.zh-CN.md") &&
      path !== resolve(root, "docs/archive/INDEX.md")
    )
      files.push(path);
  }
  return files;
}

function closing(source, start, opening, ending) {
  let depth = 1;
  for (let index = start + 1; index < source.length; index++) {
    if (source[index] === "\\") index++;
    else if (source[index] === opening) depth++;
    else if (source[index] === ending && --depth === 0) return index;
  }
  return -1;
}

function destination(value) {
  const text = value.trimStart();
  if (text.startsWith("<")) {
    const end = text.indexOf(">");
    return end < 0 ? null : text.slice(1, end);
  }
  let depth = 0;
  let end = 0;
  for (; end < text.length; end++) {
    const char = text[end];
    if (char === "\\") end++;
    else if (char === "(") depth++;
    else if (char === ")" && depth) depth--;
    else if (/\s/.test(char) && depth === 0) break;
  }
  return text.slice(0, end);
}

function linkTargets(source) {
  const text = withoutExamples(source);
  const targets = [...text.matchAll(/^ {0,3}\[[^\]\n]+\]:\s*(.+)$/gm)].map(
    (match) => destination(match[1]),
  );
  for (let index = 0; index < text.length; index++) {
    if (text[index] === "\\") {
      index++;
      continue;
    }
    if (text[index] !== "[") continue;
    const labelEnd = closing(text, index, "[", "]");
    if (labelEnd < 0 || text[labelEnd + 1] !== "(") continue;
    const targetEnd = closing(text, labelEnd + 1, "(", ")");
    if (targetEnd >= 0)
      targets.push(destination(text.slice(labelEnd + 2, targetEnd)));
  }
  return [...new Set(targets.filter(Boolean))];
}

// The catalog uses ATX headings and explicit operation IDs in generated tables.
function sectionIds(source) {
  const text = withoutExamples(source, false);
  const ids = new Set();
  for (const match of text.matchAll(/^ {0,3}#{1,6}[ \t]+(.+)$/gm)) {
    const base = match[1]
      .trim()
      .replace(/\s+#+$/, "")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/<\/?[A-Za-z][^>]*>/g, "")
      .toLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}_ -]/gu, "")
      .replaceAll(" ", "-");
    let id = base;
    for (let n = 1; ids.has(id); n++) id = base + "-" + n;
    ids.add(id);
  }
  for (const match of withoutExamples(source).matchAll(
    /<a\s+(?:id|name)=["']([^"']+)["']/gi,
  )) {
    ids.add(match[1]);
  }
  return ids;
}

async function validateLinks(root, document, articles, generatedIndexes) {
  const errors = [];
  for (const original of articles.get(document).links) {
    const value = original.replace(/\\([\\`*{}\[\]()#+\-.!_> ])/g, "$1");
    if (
      value.startsWith("#") ||
      value.startsWith("//") ||
      /^[a-z][a-z0-9+.-]*:/i.test(value)
    )
      continue;
    const pathPart = value.split(/[?#]/, 1)[0];
    if (!pathPart) continue;
    const label = `${portable(relative(root, document))}: ${original}`;
    let target, section;
    try {
      target = resolve(dirname(document), decodeURIComponent(pathPart));
      if (articles.has(target) && value.includes("#"))
        section = decodeURIComponent(value.slice(value.indexOf("#") + 1));
    } catch {
      errors.push(`${label}: invalid URL encoding.`);
      continue;
    }
    if (!inside(root, target)) {
      errors.push(`${label}: target is outside repository.`);
      continue;
    }
    if (generatedIndexes?.has(target)) continue;
    try {
      if (!inside(root, await realpath(target)))
        errors.push(`${label}: target is outside repository.`);
      else if (section && !articles.get(target).sections.has(section))
        errors.push(`${label}: linked section does not exist.`);
    } catch (error) {
      if (error.code === "ENOENT" || error.code === "ENOTDIR")
        errors.push(`${label}: linked file or directory does not exist.`);
      else throw error;
    }
  }
  return errors;
}

function catalog(documents, archived = false, zh = false, bilingual = false) {
  const escape = (value) =>
    value
      .replaceAll("\\", "\\\\")
      .replaceAll("|", "\\|")
      .replaceAll("[", "\\[")
      .replaceAll("]", "\\]");
  const reviewed =
    documents
      .map((item) => item.reviewed)
      .sort()
      .at(-1) ?? "1970-01-01";
  const lines = [
    "---",
    `status: ${archived ? "historical" : "current"}`,
    `reviewed: ${reviewed}`,
    "---",
    "",
    zh ? (archived ? "# \u9a8c\u8bc1\u8bb0\u5f55" : "# \u6587\u6863\u7d22\u5f15")
      : (archived ? "# Verification records" : "# Documentation index"),
    "",
    ...(bilingual ? [
      zh ? "[English](INDEX.md)" : "[\u7b80\u4f53\u4e2d\u6587](INDEX.zh-CN.md)",
      "",
      zh ? (archived ? "[\u8fd4\u56de\u6587\u6863](../README.zh-CN.md)" : "[\u6309\u4efb\u52a1\u9605\u8bfb](README.zh-CN.md) \u00b7 [\u9a8c\u8bc1\u8bb0\u5f55](archive/INDEX.zh-CN.md)")
         : (archived ? "[Back to the handbook](../README.md)" : "[Browse by task](README.md) \u00b7 [Verification records](archive/INDEX.md)"),
      "",
    ] : []),
    zh ? "\u8fd0\u884c `npm run docs:index` \u66f4\u65b0\u76ee\u5f55\u3002\u672b\u5217\u4e3a\u89c4\u8303\u5316\u6362\u884c\u540e\u7684 SHA-256 \u524d\u7f00\u3002"
       : "Run `npm run docs:index` to regenerate. Digests use LF-normalized content.",
    "",
  ];
  const labels = { current: "\u73b0\u884c", planned: "\u8ba1\u5212", historical: "\u8bb0\u5f55", expired: "\u5931\u6548" };
  let group;
  for (const item of documents) {
    const next = portable(dirname(item.path));
    if (next !== group) {
      if (group !== undefined) lines.push("");
      group = next;
      lines.push(
        `## ${group === "." ? (zh ? "\u5165\u53e3" : "Start here") : group}`,
        "",
        zh ? "| \u6587\u6863 | \u72b6\u6001 | \u590d\u6838\u65e5\u671f | SHA-256 |" : "| Document | Status | Reviewed | SHA-256 |",
        "|---|---|---|---|",
      );
    }
    const target = item.path.split("/").map(encodeURIComponent).join("/");
    lines.push(
      `| [${escape(item.title)}](${target}) | ${zh ? labels[item.status] : item.status} | ${item.reviewed} | ${item.sha} |`,
    );
  }
  return lines.join("\n").trimEnd() + "\n";
}

export async function runDocumentationIndex(
  repositoryRoot = repository,
  { check = false, bilingual = false } = {},
) {
  const root = await realpath(resolve(repositoryRoot));
  const docs = resolve(root, "docs");
  if ((await lstat(docs)).isSymbolicLink())
    throw new Error("Docs must be a real repository directory.");
  const archiveDirectory = await lstat(resolve(docs, "archive")).catch(
    (error) => {
      if (error.code === "ENOENT") return null;
      throw error;
    },
  );
  if (
    archiveDirectory &&
    (!archiveDirectory.isDirectory() || archiveDirectory.isSymbolicLink())
  )
    throw new Error("docs/archive must be a real repository directory.");
  const index = resolve(docs, "INDEX.md");
  const archiveIndex = resolve(docs, "archive/INDEX.md");
  const indexes = new Set([index, archiveIndex]);
  const localized = (path) => path.replace(/\.md$/, ".zh-CN.md");
  const english = (path) => path.replace(/\.zh-CN\.md$/, ".md");
  const landing = resolve(root, "README.md");
  const present = async (path) => lstat(path).then(() => true, (error) => {
    if (error.code === "ENOENT") return false;
    throw error;
  });
  const paired = bilingual || await present(landing) || await present(localized(landing));
  if (paired) {
    indexes.add(localized(index));
    indexes.add(localized(archiveIndex));
  }
  for (const path of indexes) {
    const existing = await lstat(path).catch((error) => {
      if (error.code === "ENOENT") return null;
      throw error;
    });
    if (existing?.isSymbolicLink())
      throw new Error(
        `${portable(relative(root, path))} must not be a symbolic link.`,
      );
  }
  const documents = [];
  const articles = new Map();
  const errors = [];
  for (const path of await inventory(root, docs)) {
    const source = normalize(await readFile(path, "utf8"));
    articles.set(path, {
      links: linkTargets(source),
      sections: sectionIds(source),
    });
    try {
      const entry = metadata(source, portable(relative(root, path)));
      const relativePath = portable(relative(docs, path));
      const archived = relativePath.startsWith("archive/");
      const historical = ["historical", "expired"].includes(entry.status);
      if (archived !== historical)
        throw new Error(
          archived
            ? `${relativePath}: current or planned documentation must remain outside archive.`
            : `${relativePath}: historical or expired documentation must be moved to archive.`,
        );
      documents.push({
        ...entry,
        path: relativePath,
        sha: createHash("sha256").update(source).digest("hex").slice(0, 12),
      });
    } catch (error) {
      errors.push(error.message);
    }
  }
  if (paired) {
    for (const path of [landing, localized(landing)]) {
      if (!(await present(path)) || (await lstat(path)).isSymbolicLink()) {
        errors.push("Missing repository introduction: " + path);
        continue;
      }
      const source = normalize(await readFile(path, "utf8"));
      articles.set(path, { links: linkTargets(source), sections: sectionIds(source) });
    }
    for (const path of articles.keys()) {
      const counterpart = path === english(path) ? localized(path) : english(path);
      if (!articles.has(counterpart)) errors.push("Missing translation: " + portable(relative(root, counterpart)));
    }
  }
  for (const path of articles.keys()) {
    errors.push(
      ...(await validateLinks(root, path, articles, check ? null : indexes)),
    );
  }
  if (errors.length)
    throw new Error(
      `Documentation validation failed:\n${errors.map((error) => `- ${error}`).join("\n")}`,
    );
  documents.sort(
    (a, b) =>
      portable(dirname(a.path)).localeCompare(
        portable(dirname(b.path)),
        "en",
      ) || a.path.localeCompare(b.path, "en"),
  );
  const current = documents.filter((item) => !item.path.startsWith("archive/"));
  const archived = documents
    .filter((item) => item.path.startsWith("archive/"))
    .map((item) => ({ ...item, path: item.path.slice("archive/".length) }));
  const render = (rows, historical, zh = false) =>
    catalog(rows.filter(row => row.path.endsWith(".zh-CN.md") === zh), historical, zh, paired);
  const content = render(current, false);
  const archiveContent = render(archived, true);
  for (const [target, expected] of [
    [index, content],
    [archiveIndex, archiveContent],
    ...(paired ? [[localized(index), render(current, false, true)],
      [localized(archiveIndex), render(archived, true, true)]] : []),
  ]) {
    if (check) {
      const existing = await readFile(target, "utf8").catch((error) => {
        if (error.code === "ENOENT") return "";
        throw error;
      });
      if (normalize(existing) !== expected)
        throw new Error(
          `Documentation index drift: regenerate ${portable(relative(root, target))} with npm run docs:index.`,
        );
    } else {
      await mkdir(dirname(target), { recursive: true });
      await writeFile(target, expected, "utf8");
    }
  }
  return {
    count: current.length,
    archiveCount: archived.length,
    content,
    archiveContent,
  };
}

if (
  process.argv[1] &&
  resolve(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  try {
    if (process.argv.slice(2).some((argument) => argument !== "--check"))
      throw new Error("Usage: node tooling/codegen/documentation-index.mjs [--check]");
    const result = await runDocumentationIndex(repository, {
      check: process.argv.includes("--check"),
      bilingual: true,
    });
    console.log(
      `Documentation catalogs: ${result.count} current/planned, ${result.archiveCount} archived; relative links valid.`,
    );
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
