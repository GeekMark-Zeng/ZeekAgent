import { readFileSync } from "node:fs";

// This command renders a prompt only. It never starts a paid run or changes permissions.
const scenario = JSON.parse(readFileSync(new URL("../scenarios/meeting-room.json", import.meta.url), "utf8"));
const [name, ...extra] = process.argv.slice(2);
if (extra.length || !/^sundial-[a-z0-9-]{1,48}$/u.test(name || "")) {
  throw new Error("Expected a single project name such as sundial-0123a.");
}
console.log(scenario.prompt.replace("{directory}", name));
