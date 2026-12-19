import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import { parse } from "@babel/parser";

export function checkClientImports(directory) {
  const issues = [];
  for (const group of ["client-core", "client-sdk", "desktop-bridge", "design-system", "../contracts/ipc"]) {
    const root = resolve(directory, group);
    for (const file of readdirSync(root, { recursive: true })) {
      if (!file.match(/\.tsx?$/) || file.startsWith("generated" + sep)) continue;
      const path = join(root, file);
      const ast = parse(readFileSync(path, "utf8"), {
        sourceType: "module", plugins: file.endsWith(".tsx") ? ["typescript", "jsx"] : ["typescript"], createImportExpressions: true,
      });
      const visit = (node) => {
        if (!node || typeof node !== "object") return;
        const spec = node.type === "ImportExpression" ? node.source
          : node.type === "TSImportType" ? node.argument
          : node.type === "CallExpression" && node.callee.name === "require" ? node.arguments[0]
          : ["ImportDeclaration", "ExportNamedDeclaration", "ExportAllDeclaration"].includes(node.type)
            ? node.source : undefined;
        if (spec) {
          const value = spec.value;
          const target = typeof value === "string" && value.startsWith(".")
            ? relative(directory, resolve(root, file, "..", value)).split(sep).join("/") : "";
          const within = (name) => target === name || target.startsWith(name + "/");
          const ipc = group === "desktop-bridge" && within("../contracts/ipc");
          const view = group === "design-system";
          const allowed = view
            ? within(group) || ["react", "@phosphor-icons/react"].includes(value)
            : within(group) || within("client-sdk") || ipc;
          if (!allowed)
            issues.push(relative(directory, path) + " -> " + (value ?? "<dynamic>"));
        }
        for (const child of Object.values(node)) {
          if (Array.isArray(child)) child.forEach(visit);
          else if (child?.type) visit(child);
        }
      };
      visit(ast.program);
    }
  }
  return issues;
}
