import { readFileSync } from "node:fs";

// This command renders a prompt only. It never starts a paid run or changes permissions.
const [name, ...extra] = process.argv.slice(2);
if (extra.length || (name !== "--direct" && !/^sundial-[a-z0-9-]{1,48}$/u.test(name || ""))) {
  throw new Error("Expected --direct or a single project name such as sundial-0123a.");
}
const path = name === "--direct" ? "../scenarios/booking.json" : "../scenarios/meeting-room.json";
const scenario = JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
console.log(name === "--direct" ? scenario.prompt : scenario.prompt.replace("{directory}", name));
