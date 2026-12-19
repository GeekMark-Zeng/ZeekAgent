import { readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { parse } from "@babel/parser";
import { it, expect } from "vitest";
import {
  operations,
  resolveSchema,
  variants,
} from "../../packages/client-core/settings/schema-tools";
import { record, records, text, type RecordValue } from "../../packages/client-core/records";
const root = new URL("../../apps/studio/src", import.meta.url).pathname.replace(
  /^\/([A-Z]:)/,
  "$1",
);
function files(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory()
      ? entry.name === "contracts"
        ? []
        : files(join(directory, entry.name))
      : /\.(ts|tsx)$/.test(entry.name)
        ? [join(directory, entry.name)]
        : [],
  );
}
function property(node: unknown, key: string) {
  return records(record(node).properties).find(
    (property) =>
      !property.computed &&
      (record(property.key).name === key || record(property.key).value === key),
  )?.value;
}
function keys(node: unknown) {
  return records(record(node).properties)
    .filter(
      (property) => property.type === "ObjectProperty" && !property.computed,
    )
    .map(
      (property) =>
        text(record(property.key).name) || text(record(property.key).value),
    );
}
function schemaKeys(raw: unknown): string[] {
  const schema = resolveSchema(raw);
  return [
    ...Object.keys(record(schema.properties)),
    ...variants(schema).flatMap(schemaKeys),
  ];
}
it("binds literal UI request paths, queries and body fields to the public contract", () => {
  const issues: string[] = [];
  for (const file of files(root)) {
    const ast = parse(readFileSync(file, "utf8"), {
      sourceType: "module",
      plugins: ["typescript", "jsx"],
    });
    const walk = (value: unknown) => {
      const node = record(value);
      if (node.type === "CallExpression") {
        const args = Array.isArray(node.arguments) ? node.arguments : [];
        const callee = record(node.callee);
        const name = text(callee.name) || text(record(callee.property).name);
        let id = "",
          options: unknown,
          body: unknown;
        if (
          ["request", "useQuery", "read", "list", "mutate", "set"].includes(
            name,
          ) &&
          record(args[0]).type === "StringLiteral"
        ) {
          id = text(record(args[0]).value);
          options = args[1];
          body = property(options, "body");
        } else if (name === "openAction") {
          id = text(record(property(args[0], "operation")).value);
          options = property(args[0], "options");
          body = property(args[0], "initial");
        }
        const operation = operations.find((operation) => operation.id === id);
        if (operation) {
          const prefix = `${relative(root, file)}:${record(record(node.loc).start).line} ${id}`;
          for (const location of ["path", "query"]) {
            const allowed = operation.parameters
              .filter((parameter) => parameter.in === location)
              .map((parameter) => parameter.name);
            for (const key of keys(property(options, location)))
              if (!allowed.includes(key))
                issues.push(`${prefix}: unknown ${location} field ${key}`);
          }
          const allowed = schemaKeys(operation.body);
          if (allowed.length)
            for (const key of keys(body))
              if (!allowed.includes(key))
                issues.push(`${prefix}: unknown body field ${key}`);
        }
      }
      for (const [key, child] of Object.entries(node))
        if (!["loc", "start", "end"].includes(key)) {
          if (Array.isArray(child)) child.forEach(walk);
          else if (child && typeof child === "object") walk(child);
        }
    };
    walk(ast);
  }
  expect(issues).toEqual([]);
});
