// Run only authenticated, offline fixtures. Keep all imported project bytes
// and their service journals outside the checkout and clean them up together.
import assert from "node:assert/strict";
import { mkdtemp, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, isAbsolute, join, relative, sep } from "node:path";
import { buildHelper } from "../../../evals/runners/build.mjs";
import { checkedRuntime } from "../../../evals/runners/runtime.mjs";
import { paired, repo, withService } from "../../benchmarks/native-service.mjs";
import { receipt, withLoopback } from "../../benchmarks/release-model.mjs";
import { answer, system } from "../coordination/scenario.mjs";
import { checkedDirectory } from "./inputs.mjs";

export async function temporary(action) {
  const base = checkedDirectory(await realpath(tmpdir()));
  const inRepo = relative(repo, base);
  assert.ok(inRepo === ".." || inRepo.startsWith(".." + sep) || isAbsolute(inRepo), "Set TEMP outside the checkout");
  const root = await mkdtemp(join(base, "zeek-offline-"));
  try {
    return await action(checkedDirectory(root));
  } finally {
    assert.equal(dirname(checkedDirectory(root)), base);
    await rm(root, { recursive: true, maxRetries: 12, retryDelay: 200 });
  }
}

export const results = (input) => input.messages.filter((row) => row.role === "tool").map((row) => receipt([row]));

export function controlled(build, run, { browser = false } = {}) {
  assert.equal(process.platform, "win32", "Requires the installed Windows Studio runtime");
  return temporary(async (root) => {
    const before = checkedRuntime();
    const respond = await build(root);
    const model = {
      count: 0,
      respond(input) {
        assert.equal(input.max_completion_tokens, 128_000);
        if (system(input).includes("conversation title")) return answer("Recorded project review");
        return respond(input);
      },
    };
    const observer = browser ? buildHelper("zeekagent-replay-job") : null;
    const prior = process.env.GIT_CEILING_DIRECTORIES;
    process.env.GIT_CEILING_DIRECTORIES = root;
    try {
      const tested = await withLoopback(model, async (endpoint, check) => {
        const profile = join(root, "profile");
        const execute = async (client) => {
          const result = await run(client, { root, endpoint, check });
          check();
          return result;
        };
        return browser ? paired(profile, join(root, "browser"), observer, execute) : withService(profile, execute);
      });
      assert.equal(checkedRuntime().receiptHash, before.receiptHash);
      return { ...tested, local_requests: model.count };
    } finally {
      if (prior === undefined) delete process.env.GIT_CEILING_DIRECTORIES;
      else process.env.GIT_CEILING_DIRECTORIES = prior;
    }
  });
}
