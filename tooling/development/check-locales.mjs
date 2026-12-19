import { parse } from "@babel/parser";
import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
const root = resolve(import.meta.dirname, "../../apps/studio/src");
const design = resolve(import.meta.dirname, "../../packages/design-system");
const dictionary = Object.assign(
  {},
  ...readdirSync(join(design, "locales"))
    .filter((name) => name.endsWith(".zh.json"))
    .map((name) =>
      JSON.parse(readFileSync(join(design, "locales", name), "utf8")),
    ),
);
const candidates = new Set();
const add = (value) => {
  const key = value?.trim().replace(/\s+/g, " ");
  if (key && /[A-Za-z]/.test(key)) candidates.add(key);
};
const expression = (node) => {
  if (!node) return;
  if (node.type === "StringLiteral") add(node.value);
  else if (node.type === "ConditionalExpression") {
    expression(node.consequent);
    expression(node.alternate);
  } else if (node.type === "LogicalExpression") expression(node.right);
};
function files(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory()
      ? entry.name === "contracts" || entry.name === "locales"
        ? []
        : files(join(directory, entry.name))
      : /\.(tsx)$/.test(entry.name)
        ? [join(directory, entry.name)]
        : [],
  );
}
for (const path of [...files(root), ...files(design)]) {
  const ast = parse(readFileSync(path, "utf8"), {
    sourceType: "module",
    plugins: ["typescript", "jsx"],
  });
  const walk = (node, parent) => {
    if (!node || typeof node !== "object") return;
    if (
      node.type === "JSXElement" &&
      node.openingElement.attributes.some(
        (attribute) => attribute.name?.name === "data-no-i18n",
      )
    )
      return;
    if (node.type === "JSXText") add(node.value);
    if (
      node.type === "JSXExpressionContainer" &&
      parent?.type !== "JSXAttribute"
    )
      expression(node.expression);
    if (
      node.type === "JSXAttribute" &&
      [
        "label",
        "title",
        "placeholder",
        "description",
        "eyebrow",
        "hint",
        "aria-label",
        "data-tooltip",
      ].includes(node.name?.name) &&
      node.value?.type === "StringLiteral"
    )
      add(node.value.value);
    for (const [key, value] of Object.entries(node)) {
      if (["loc", "start", "end"].includes(key)) continue;
      if (Array.isArray(value)) value.forEach((child) => walk(child, node));
      else if (value && typeof value === "object") walk(value, node);
    }
  };
  walk(ast);
}
const operations = JSON.parse(
  readFileSync(join(root, "../../../packages/client-sdk/generated/operations.json"), "utf8"),
);
const humanize = (value) =>
  value
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replaceAll("_", " ")
    .replace(/^./, (letter) => letter.toUpperCase());
for (const operation of operations) add(humanize(operation.id));
const missing = [...candidates].filter((value) => !dictionary[value]).sort();
if (missing.length) {
  console.log(JSON.stringify(missing, null, 2));
  process.exitCode = 1;
} else
  console.log(
    `Chinese copy covers ${candidates.size} static UI labels and public operations.`,
  );
