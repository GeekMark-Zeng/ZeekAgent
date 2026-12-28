import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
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
  reviewing,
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

async function scopeCase(request, verify, classify, filename = "note.md") {
  const seen = [];
  await local(
    (data) => {
      if (planning(data))
        return answer(plan(request, name, "Write the signed release note."));
      const ordinary = scope(data);
      if (ordinary) {
        const [pending] = body(data.messages[1]).pending;
        seen.push(pending);
        if (classify) return classify(pending);
        // Reproduce a provider interpreting a routing label as a project-relative directory.
        if (pending.includes(header)) return admission(name, header + context);
        if (pending.includes("only under Release/"))
          return admission(name, "only under Release/");
        return ordinary;
      }
      const results = observations(data);
      if (!results.length)
        return tool("write_file", { path: filename, content: note });
      if (classify && results.length === 1 && results[0].error) {
        assert.match(results[0].error, /\u6587\u4ef6\u64cd\u4f5c\u8303\u56f4/);
        return tool("ask_user", {
          prompt: "Which file do you intend to edit?",
        });
      }
      if (results.length === 1) return tool("read_file", { path: filename });
      if (results.length === 2) return assurance([request], filename, true);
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
      const run = await finished(client, task.run_id);
      assert.equal(row(await client.get(path + "/requirements")).text, request);
      await verify(join(folder, filename), seen, run);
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

test("a workspace-only instruction permits the original ticket to create its deliverable at the root", async () => {
  const fixture = new URL(
    "../../../evals/scenarios/booking.json",
    import.meta.url,
  );
  const work =
    context.split("\uff0c")[0] +
    "\uff0c\u5e76\u5411\u6211\u7b80\u8981\u6c47\u62a5\u771f\u5b9e\u7684\u9636\u6bb5\u6210\u679c\u3001" +
    "\u5173\u952e\u963b\u585e\u548c\u6700\u7ec8\u7ed3\u8bba\u3002" +
    JSON.parse(await readFile(fixture, "utf8")).prompt;
  await scopeCase(
    header + work,
    async (file, seen) => {
      assert.equal(await readFile(file, "utf8"), note);
      assert.deepEqual(seen, [work]);
    },
    () => admission(".", context.split("\uff0c")[0]),
  );
});

test("a bound workspace accepts root delivery with separate technical and business constraints", async () => {
  const fixture = new URL("../../../evals/scenarios/stock.json", import.meta.url);
  const { dispatch, prompt } = JSON.parse(await readFile(fixture, "utf8"));
  const request = dispatch.replace("<workspace>", name) + prompt;
  await scopeCase(
    request,
    async (file, seen) => {
      assert.deepEqual(seen, [request.slice(header.length)]);
      assert.equal(await readFile(file, "utf8"), note);
    },
    () => admission(".", context.split("\uff0c")[0]),
    "stock.mjs",
  );
});

test("a root marker with an invented quote never removes the write hold", async () => {
  const work = context + "Write a signed release note only in docs/.";
  await scopeCase(
    header + work,
    async (file, seen, run) => {
      await assert.rejects(readFile(file), { code: "ENOENT" });
      assert.deepEqual(seen, [work]);
      assert.equal(run.status, "waiting_input");
    },
    () => admission(".", "Write at the root of this workspace."),
  );
});

test("a genuine workspace excerpt cannot erase a more specific folder instruction", async () => {
  const work = context + "Write a signed release note only in docs/.";
  await scopeCase(
    header + work,
    async (file, seen, run) => {
      await assert.rejects(readFile(file), { code: "ENOENT" });
      assert.deepEqual(seen, [work]);
      assert.equal(run.status, "waiting_input");
    },
    () => admission(".", context.split("\uff0c")[0]),
  );
});

test("a scope decision missing the required write_scope field cannot allow file creation", async () => {
  const work = context + "Write a signed release note only in docs/.";
  await scopeCase(
    header + work,
    async (file, seen, run) => {
      await assert.rejects(readFile(file), { code: "ENOENT" });
      assert.deepEqual(seen, [work]);
      assert.equal(run.status, "waiting_input");
    },
    () =>
      tool("resolve_task_scope", {
        action: "keep",
        evidence: "",
        release_ids: [],
        question: "",
      }),
  );
});

test("a nonexistent restriction ID needs clarification without closing the run", async () => {
  const work = context + "Write a signed release note only in docs/.";
  await scopeCase(
    header + work,
    async (file, seen, run) => {
      await assert.rejects(readFile(file), { code: "ENOENT" });
      assert.deepEqual(seen, [work]);
      assert.equal(run.status, "waiting_input");
    },
    () =>
      tool("resolve_task_scope", {
        action: "release",
        evidence: "only in docs/",
        write_scope: null,
        release_ids: [16],
        question: "",
      }),
  );
});

for (const hasFiles of [false, true]) {
  test(hasFiles
    ? "pending file scope leaves existing work available for independent review"
    : "an unresolved scope in an empty work item stops without spending reviews", async () => {
    const request = header + context + "Implement the CLI only under src/. Test the result.";
    let reviewers = 0;
    let denied = false;
    await local(
      (data) => {
        if (planning(data)) return answer(plan(request, name, "Implement the CLI and test it."));
        if (scope(data)) return admission(".", context.split("\uff0c")[0]);
        if (reviewing(data)) {
          reviewers++;
          return tool("report_missing_evidence", { reason: "No product change to verify." });
        }
        const last = observations(data).at(-1);
        if (!last) return tool("write_file", { path: "app.mjs", content: "export const done = true;" });
        denied = Boolean(last.error);
        return answer("I could not write the requested program. The write scope needs clarification.");
      },
      async (client, { folder, endpoint, check }) => {
        if (hasFiles) await writeFile(join(folder, "existing.mjs"), "export const existing = true;");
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
        const task = await detail(client, goal.id);
        const run = await finished(client, task.run_id);
        check();
        assert.ok(denied);
        assert.equal(run.status, "failed");
        await assert.rejects(readFile(join(folder, "app.mjs")), { code: "ENOENT" });
        if (hasFiles) assert.ok(reviewers > 0);
        else assert.equal(reviewers, 0);
      },
    );
  });
}
