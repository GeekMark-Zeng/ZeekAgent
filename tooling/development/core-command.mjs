import { resolve } from "node:path";

function run(binary, args) {
  return ["run", "--quiet", "--locked", "-p", binary, "--bin", binary, "--", ...args];
}

function profile(args, root) {
  const result = [];
  let explicit = false;
  for (let n = 0; n < args.length; n++) {
    const arg = args[n];
    if (arg === "--data-dir" || arg.startsWith("--data-dir=")) {
      const value = arg === "--data-dir" ? args[++n] : arg.slice("--data-dir=".length);
      if (!value || value.startsWith("--") || explicit) throw new Error("Expected one non-empty data directory.");
      result.push("--data-dir", resolve(root, value));
      explicit = true;
    } else {
      result.push(arg);
    }
  }
  if (!explicit && args.some((arg) => /^--review-sha256(?:=|$)/.test(arg))) {
    throw new Error("Read-only inspection requires an explicit candidate --data-dir.");
  }
  if (!explicit && !args.includes("--surface")) {
    result.push("--data-dir", resolve(root, ".dev/core-service/local"));
  }
  return result;
}

export function nativeCommand(task, args, root) {
  switch (task) {
    case "setup":
      return ["build", "--locked", "--workspace", "--bins", ...args];
    case "test":
      return ["test", "--locked", ...args];
    case "cli":
      if (args[0] === "database") return run("zeekagent-migrate", args.slice(1));
      if (!/^--(?:host|port|allowed-origin|data-dir|review-sha256|surface)(?:=|$)/.test(args[0])) {
        return run("zeekagent", args);
      }
      return run("zeekagent-server", profile(args, root));
    case "serve":
      return run("zeekagent-server", profile(args, root));
    default:
      throw new Error("Expected setup, serve, cli or test.");
  }
}
