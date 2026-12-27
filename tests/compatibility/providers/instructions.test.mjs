// These samples run against disposable, independent Studio profiles only.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { link, mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { scope, tool } from "../coordination/scenario.mjs";
import { answer, begin, chat, configure, model, project, result, schema, sessionPath, workspace } from "./service.mjs";

const system = (body) => JSON.stringify(body.messages.filter((m) => ["system", "developer"].includes(m.role)));
const rules = (path, text) => writeFile(join(path, "AGENTS.md"), text);
const sibling = "Never include the unattached silver branch.";
const nested = "Review the violet rule before changing source.";
const top = "Respect the amber protocol.";
const user = "Use the user's lavender guideline.";
const profile = "Follow the profile's copper guideline.";

async function fixture(t, handle, { tools = true, global = false } = {}) {
  const world = await project(t);
  const requests = [];
  const peer = await chat(t, (input) => {
    const decision = scope(input);
    if (decision) {
      assert.ok(
        !system(input).includes("Applicable AGENTS.md"),
        "Scope classification must not consume repository rules",
      );
      return decision;
    }
    const exchange = { input, system: system(input) };
    return handle(world, exchange, requests.push(exchange));
  });
  await world.restart(async (client) => {
    await configure(client, peer.endpoint, { model_profiles: [model("fixture", { tool_calling: tools })] });
    await client.patch("/service/settings", { pipeline: { intent: "off", verification: { enabled: false } } });
  });
  if (global) {
    // A paired service ignores environment overrides and uses its own home.
    const home = join(world.profile, "home", ".agents");
    await mkdir(home, { recursive: true });
    await rules(home, user);
    await rules(world.profile, profile);
  }
  return {
    ...world,
    requests,
    run: (client, options = {}) =>
      begin(client, "Follow the applicable local guidelines.", {
        harness_mode: "sim",
        ...options,
      }),
    check: peer.check,
  };
}

async function observed(client, task) {
  const context = schema("Context", await client.get(sessionPath(task) + "/context"));
  const references = context.instruction_sources ?? [];
  const sources = [];
  for (const ref of references) {
    const meta = schema("Artifact", await client.get("/artifacts/" + ref.id));
    assert.equal(meta.version, ref.version);
    assert.equal(meta.digest, ref.digest);
    const text = await (await client.fetch("/artifacts/" + ref.id + "/content")).text();
    assert.equal("sha256:" + createHash("sha256").update(text).digest("hex"), ref.digest);
    sources.push(text);
  }
  return sources;
}

test("text-only conversations load user and private profile instructions in order", async (t) => {
  const world = await fixture(t, () => answer("Hello"), { global: true, tools: false });
  await rules(world.folder, sibling);
  await world.restart(async (client) => {
    const task = await world.run(client);
    assert.equal((await result(client, task)).status, "succeeded");
    const [{ input, system }] = world.requests;
    assert.ok(!input.tools?.length);
    assert.ok(system.includes(user) && system.indexOf(user) < system.indexOf(profile));
    assert.ok(!system.includes(sibling));
    assert.deepEqual(await observed(client, task), [user, profile]);
  });
});

test("the joint instruction size limit is checked before any model input is sent", async (t) => {
  const world = await fixture(t, () => answer("Unexpected."), { global: true, tools: false });
  await rules(world.profile, "a".repeat(4 * 1024 * 1024 - 1));
  await world.restart(async (client) => {
    const task = await world.run(client);
    assert.notEqual((await result(client, task)).status, "succeeded");
    assert.deepEqual(world.requests, []);
  });
});

test("a profile instruction cannot use a hard link to read an unrelated document", async (t) => {
  const world = await fixture(t, () => answer("Unexpected."), { tools: false });
  const outside = join(world.root, "unrelated.txt");
  await writeFile(outside, sibling);
  await link(outside, join(world.profile, "AGENTS.md"));
  await world.restart(async (client) => {
    const task = await world.run(client);
    assert.notEqual((await result(client, task)).status, "succeeded");
    assert.deepEqual(world.requests, []);
    assert.equal(await readFile(outside, "utf8"), sibling);
  });
});

for (const mode of ["sim", "standard"]) {
  test(mode + " defers a nested write until its own instructions are visible, with no unrelated rules", async (t) => {
    const world = await fixture(t, ({ folder }, exchange, index) => {
      exchange.exists = existsSync(join(folder, "src", "new.txt"));
      if (index > 2) return answer("Written.");
      return tool(mode === "sim" ? "write" : "write_file", { path: "src/new.txt", content: "verified" });
    });
    const folder = world.folder;
    await mkdir(join(folder, "src"));
    await mkdir(join(folder, "other"));
    await rules(folder, top);
    await rules(join(folder, "src"), nested);
    await rules(join(folder, "other"), sibling);
    await world.restart(async (client) => {
      const task = await world.run(client, {
        workspace_id: await workspace(client, folder),
        permission_level: "workspace_full",
        harness_mode: mode,
      });
      const run = await result(client, task);
      world.check();
      assert.equal(run.status, "succeeded");
      const calls = world.requests;
      assert.deepEqual(
        calls.map((c) => c.exists),
        [false, false, true],
      );
      assert.ok(calls[0].system.includes(top) && !calls[0].system.includes(nested));
      assert.ok(calls[1].system.includes(nested));
      assert.match(JSON.stringify(calls[1].input.messages), /instructions_required/);
      for (const item of calls) {
        assert.ok(!JSON.stringify(item.input.messages).includes(sibling));
        assert.equal(item.system.split(top).length, 2);
        assert.ok(item.system.split(nested).length <= 2);
      }
      assert.equal(await readFile(join(folder, "src", "new.txt"), "utf8"), "verified");
      assert.deepEqual(await observed(client, task), [top, nested]);
      const contexts = (await client.get(sessionPath(task) + "/contexts")).items;
      const refs = contexts.flatMap((c) => c.instruction_sources ?? []);
      assert.equal(new Set(refs.map((r) => r.id)).size, 2);
    });
  });
}

test("a changed root instruction is re-read before an already prepared write can take effect", async (t) => {
  const world = await fixture(t, async ({ folder }, exchange, index) => {
    if (index === 1) await rules(folder, nested);
    exchange.exists = existsSync(join(folder, "new.txt"));
    if (index > 2) return answer("Written.");
    return tool("write", { path: "new.txt", content: "verified" });
  });
  await rules(world.folder, top);
  await world.restart(async (client) => {
    const task = await world.run(client, {
      workspace_id: await workspace(client, world.folder),
      permission_level: "workspace_full",
    });
    assert.equal((await result(client, task)).status, "succeeded");
    assert.deepEqual(
      world.requests.map((c) => c.exists),
      [false, false, true],
    );
    assert.ok(world.requests[0].system.includes(top));
    assert.ok(world.requests[1].system.includes(nested) && !world.requests[1].system.includes(top));
    assert.deepEqual(await observed(client, task), [nested]);
  });
});

test("a minimal directory read selects only its own applicable rule on the next request", async (t) => {
  const world = await fixture(t, (_, __, index) =>
    index === 1 ? tool("read", { directory: "src" }) : answer("Inspected."),
  );
  await mkdir(join(world.folder, "src"));
  await mkdir(join(world.folder, "other"));
  await rules(join(world.folder, "src"), nested);
  await rules(join(world.folder, "other"), sibling);
  await world.restart(async (client) => {
    const task = await world.run(client, { workspace_id: await workspace(client, world.folder) });
    assert.equal((await result(client, task)).status, "succeeded");
    assert.equal(world.requests.length, 2);
    assert.ok(!world.requests[0].system.includes(nested));
    assert.ok(world.requests[1].system.includes(nested));
    assert.ok(!world.requests[1].system.includes(sibling));
    assert.deepEqual(await observed(client, task), [nested]);
  });
});

test("recursive deletion first reviews the captured descendant rules without scanning a sibling", async (t) => {
  const world = await fixture(t, (_, exchange) => {
    if (exchange.system.includes(nested)) return answer("The directory should be preserved.");
    if (!exchange.input.tools.some((tool) => tool.function.name === "delete_directory")) {
      return tool("search_tools", { query: "delete_directory", load: true });
    }
    return tool("delete_directory", { path: "src" });
  });
  await mkdir(join(world.folder, "src", "inner"), { recursive: true });
  await mkdir(join(world.folder, "other"));
  await rules(join(world.folder, "src"), top);
  await rules(join(world.folder, "src", "inner"), nested);
  await rules(join(world.folder, "other"), sibling);
  await world.restart(async (client) => {
    const task = await world.run(client, {
      workspace_id: await workspace(client, world.folder),
      harness_mode: "standard",
      permission_level: "workspace_full",
    });
    const final = await result(client, task);
    assert.equal(final.status, "succeeded");
    const system = world.requests.at(-1).system;
    assert.ok(system.includes(top) && system.indexOf(top) < system.indexOf(nested));
    assert.ok(!system.includes(sibling));
    assert.deepEqual(await observed(client, task), [top, nested]);
    assert.equal(await readFile(join(world.folder, "src/inner/AGENTS.md"), "utf8"), nested);
  });
});

test("a fresh session cannot reuse another workspace's observed instructions", async (t) => {
  const world = await fixture(t, () => answer("Ready."));
  await rules(world.folder, nested);
  const other = join(world.root, "separate");
  await mkdir(other);
  await rules(other, sibling);
  await world.restart(async (client) => {
    for (const [folder, expected] of [
      [world.folder, nested],
      [other, sibling],
    ]) {
      const task = await world.run(client, { workspace_id: await workspace(client, folder) });
      assert.equal((await result(client, task)).status, "succeeded");
      assert.deepEqual(await observed(client, task), [expected]);
    }
    assert.equal(world.requests.length, 2);
    assert.ok(!world.requests[0].system.includes(sibling));
    assert.ok(!world.requests[1].system.includes(nested));
  });
});

test("copying original bytes considers both the source and destination rule sets", async (t) => {
  const data = Buffer.from([0, 1, 7, 255, 90]);
  const source_digest = "sha256:" + createHash("sha256").update(data).digest("hex");
  const world = await fixture(t, ({ folder }, exchange, n) => {
    exchange.written = existsSync(join(folder, "to", "copy.bin"));
    if (n > 2) return answer("Done.");
    return tool("write", { path: "to/copy.bin", source_path: "from/source.bin", source_digest });
  });
  for (const dir of ["from", "to"]) await mkdir(join(world.folder, dir));
  await writeFile(join(world.folder, "from", "source.bin"), data);
  await rules(join(world.folder, "from"), top);
  await rules(join(world.folder, "to"), nested);
  await world.restart(async (client) => {
    const task = await world.run(client, {
      workspace_id: await workspace(client, world.folder),
      permission_level: "workspace_full",
    });
    assert.equal((await result(client, task)).status, "succeeded");
    assert.deepEqual(
      world.requests.map((r) => r.written),
      [false, false, true],
    );
    assert.ok(world.requests[1].system.includes(top) && world.requests[1].system.includes(nested));
    assert.deepEqual(await observed(client, task), [top, nested]);
    assert.deepEqual(await readFile(join(world.folder, "to", "copy.bin")), data);
  });
});
