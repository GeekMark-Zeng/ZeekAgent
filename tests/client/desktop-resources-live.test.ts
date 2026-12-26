import { randomUUID } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { coreFixture } from "./helpers/desktop-core-fixture";
import { number, record, records, text } from "../../packages/client-core/records";

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "desktop versioned resource operations",
  () => {
    let core: Awaited<ReturnType<typeof coreFixture>>;
    beforeEach(async () => {
      core = await coreFixture();
      await core.configureModel();
    }, 30000);
    afterEach(async () => {
      await core?.dispose();
    }, 30000);
    async function approve(ids: unknown) {
      for (const id of Array.isArray(ids) ? ids : []) {
        const approval = await core.call("getApproval", undefined, {
          approval_id: id,
        });
        if (approval.status !== "pending") continue;
        expect(approval.allowed_decisions).toContain("approve");
        await core.call(
          "decideApproval",
          {
            expected_version: approval.version,
            decision: "approve",
            action_digest: approval.action_digest,
            grant_scope: "none",
          },
          { approval_id: id },
          number(approval.version),
        );
      }
    }
    async function completed(id: string) {
      for (let attempt = 0; attempt < 300; attempt++) {
        const job = await core.call("getJob", undefined, { job_id: id });
        if (job.status === "succeeded") return record(job.result);
        expect(["failed", "cancelled", "recovery_required"]).not.toContain(
          job.status,
        );
        if (job.status === "waiting_approval") await approve(job.approval_ids);
        await sleep(100);
      }
      throw new Error("The resource job did not finish.");
    }

    it("imports a reviewed skill, searches a memory and exports a real artifact", async () => {
      const skill = join(core.root, "source-skill");
      await mkdir(skill);
      await writeFile(
        join(skill, "SKILL.md"),
        "---\nname: studio-skill\ndescription: Local protocol fixture.\n---\n\n# Verification\n\nRead context before editing.\n",
      );
      const plan = await core.call("planSkillImport", {
        source_ref: { kind: "local", path: skill },
        write_scope: { scope: "user" },
        conflict_policy: "reject",
      });
      expect(records(plan.components).length).toBeGreaterThan(0);
      await approve(plan.approval_ids);
      const ready = await core.call("getInstallationPlan", undefined, {
        plan_id: text(plan.id),
      });
      const accepted = await core.call(
        "executeInstallationPlan",
        { expected_version: ready.version, plan_digest: ready.digest },
        { plan_id: text(plan.id) },
        number(ready.version),
      );
      const installed = await completed(text(accepted.job_id));
      const resource = await core.call("getSkill", undefined, {
        skill_id: text(installed.installed_resource_id),
      });
      expect(record(resource.definition).name).toBe("studio-skill");
      const memory = await core.call("createMemory", {
        scope: "user",
        content: "Desktop transport uses TypeScript IPC.",
        category: "constraint",
        never_forget: true,
      });
      expect(
        JSON.stringify(
          await core.call("searchMemories", {
            query: "TypeScript IPC",
            scope: "user",
            mode: "keyword",
            limit: 10,
          }),
        ),
      ).toContain(text(memory.id));
      const started = await core.startSession();
      await core.settled(text(record(started.run).run_id));
      const exported = await core.call(
        "exportWorkspace",
        {
          selection: [
            "configuration",
            "agents",
            "skills",
            "workflows",
            "memories",
          ],
        },
        { workspace_id: text(record(started.session).workspace_id) },
      );
      const result = await completed(text(exported.job_id));
      const artifact = await core.call("getArtifact", undefined, {
        artifact_id: text(result.artifact_id),
      });
      expect(artifact.status).toBe("ready");
      expect(number(artifact.byte_length)).toBeGreaterThan(0);
    }, 60000);

    it("reviews a captured file without replacing a newer workspace edit", async () => {
      const root = join(core.root, "project");
      await mkdir(root);
      await writeFile(join(root, "note.txt"), "before\n");
      core.model.inspect({ path: "note.txt", quote: "before" });
      const started = await core.startSession("Review the fixture.");
      const setup = await core.settled(text(record(started.run).run_id));
      expect(setup.status, text(setup.reason)).toBe("succeeded");
      expect(records(setup.phases).find((phase) => phase.phase === "verify")).toMatchObject({
        status: "completed",
        details: { reports: { acceptance: { report: { status: "passed" } } } },
      });
      const copyId = text(record(started.session).working_copy_id);
      const copy = await core.until(
        "getWorkingCopy",
        { copy_id: copyId },
        (value) => value.status === "ready",
      );
      expect(copy.storage_mode).toBe("workspace");
      await writeFile(join(root, "note.txt"), "after\n");
      const captured = await core.call(
        "createChangeSet",
        {},
        { copy_id: copyId },
        number(copy.version),
      );
      const result = await completed(text(captured.job_id));
      const files = records(
        (
          await core.call("listChangeFiles", undefined, {
            changeset_id: text(result.changeset_id),
          })
        ).items,
      );
      expect(files).toHaveLength(1);
      expect(files[0].path).toBe("note.txt");
      await writeFile(join(root, "note.txt"), "newer edit\n");
      const content = await core.client.request(
        {
          request_id: randomUUID(),
          operation: "getArtifactContent",
          path: { artifact_id: text(files[0].after_artifact_id) },
          query: {},
          headers: {},
        },
        new AbortController().signal,
      );
      expect(Buffer.from(content.body_base64!, "base64").toString()).toBe(
        "after\n",
      );
      expect(await readFile(join(root, "note.txt"), "utf8")).toBe(
        "newer edit\n",
      );
    }, 60000);

    it("replays cleanup once and preserves the source project when deleting a session", async () => {
      const started = await core.startSession();
      const session = record(started.session);
      expect(
        (await core.settled(text(record(started.run).run_id))).status,
      ).toBe("succeeded");
      await core.until(
        "getSessionTitleJob",
        { session_id: text(session.id) },
        (value) => ["succeeded", "failed"].includes(text(value.status)),
      );
      const source = join(core.root, "project", "keep.txt");
      await writeFile(source, "preserved source");
      const fresh = await core.call("getSession", undefined, {
        session_id: text(session.id),
      });
      const input = {
        request_id: randomUUID(),
        operation: "deleteSession" as const,
        path: { session_id: text(session.id) },
        query: {},
        headers: { "If-Match": `"${fresh.version}"` },
      };
      const accepted = await core.client.request(
        input,
        new AbortController().signal,
      );
      expect(accepted.status).toBe(202);
      expect(
        (await core.client.request(input, new AbortController().signal)).data,
      ).toEqual(accepted.data);
      await completed(text(record(accepted.data).job_id));
      expect(await readFile(source, "utf8")).toBe("preserved source");
      await expect(
        core.call("getSession", undefined, { session_id: text(session.id) }),
      ).rejects.toMatchObject({ detail: { status: 404 } });
    }, 60000);
  },
);
