import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import {
  answer,
  assurance,
  body,
  detail,
  finished,
  install,
  local,
  modelName,
  note,
  objective,
  observations,
  plan,
  planned,
  planning,
  register,
  row,
  scope,
  tool,
} from "./scenario.mjs";

function admission(target, evidence) {
  return tool("resolve_task_scope", {
    action: "restrict",
    evidence,
    write_scope: {
      allow: [
        {
          kind: "subtree",
          path: target,
          operations: ["create", "write", "delete"],
        },
      ],
      deny: [],
    },
    question: "",
    release_ids: [],
  });
}

const name = "Release";
const header =
  "\u8bf7\u73b0\u5728\u53ea\u7ed9\u5df2\u767b\u8bb0\u7684\u5de5\u4f5c\u533a Release \u6d3e\u53d1\u4e00\u5f20\u5f00\u53d1\u5de5\u5355\uff0c";
const context =
  "\u4ec5\u5728\u8fd9\u4e2a\u5de5\u4f5c\u533a\u6267\u884c\uff0c\u5e76\u5411\u6211\u6c47\u62a5\u8fdb\u5ea6\u3002";

async function scopeCase(request, verify) {
  const seen = [];
  await local(
    (data) => {
      if (planning(data))
        return answer(plan(request, name, "Write the signed release note."));
      const ordinary = scope(data);
      if (ordinary) {
        const [pending] = body(data.messages[1]).pending;
        seen.push(pending);
        // Reproduce a provider interpreting a routing label as a project-relative directory.
        if (pending.includes(header)) return admission(name, header + context);
        if (pending.includes("only under Release/"))
          return admission(name, "only under Release/");
        return ordinary;
      }
      const results = observations(data);
      if (!results.length)
        return tool("write_file", { path: "note.md", content: note });
      if (results.length === 1) return tool("read_file", { path: "note.md" });
      if (results.length === 2) return assurance([request], "note.md", true);
      return answer("Finished checking the file.");
    },
    async (client, { folder, endpoint }) => {
      const epoch = await install(client, endpoint, true);
      await register(client, folder);
      const path = await objective(client, epoch, request, {
        execution_settings: {
          permission_level: "workspace_full",
          model_ref: modelName,
          harness_mode: "standard",
          verification_strategy: "standard",
        },
      });
      const goal = await planned(client, path);
      assert.equal(goal.planning.status, "proposed");
      const task = await detail(client, goal.id);
      await finished(client, task.run_id);
      assert.equal(row(await client.get(path + "/requirements")).text, request);
      await verify(join(folder, "note.md"), seen);
    },
  );
}

test("the bound recipient is not offered as a nested output directory", async () => {
  const work = context + "Write note.md with the signed release.";
  await scopeCase(header + work, async (file, seen) => {
    assert.equal(await readFile(file, "utf8"), note);
    assert.deepEqual(seen, [work]);
  });
});

test("a real same-named subtree restriction survives address resolution", async () => {
  const work = context + "Write the release note only under Release/.";
  await scopeCase(header + work, async (file, seen) => {
    await assert.rejects(readFile(file), { code: "ENOENT" });
    assert.deepEqual(seen, [work]);
  });
});
