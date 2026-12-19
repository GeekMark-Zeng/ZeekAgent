// @vitest-environment jsdom
import { it, expect, beforeEach } from "vitest";
import { JobRegistry } from "../../packages/client-core/job-registry";
beforeEach(() => localStorage.clear());
it("restores observed jobs only for the matching CoreService endpoint", () => {
  const first = new JobRegistry();
  first.useConnection("http://127.0.0.1:8765/");
  first.observe({ job_id: "job", status: "queued" });
  const second = new JobRegistry();
  second.useConnection("http://127.0.0.1:8766/");
  expect(second.snapshot()).toEqual([]);
  second.useConnection("http://127.0.0.1:8765/");
  expect(second.snapshot()).toHaveLength(1);
  expect(second.snapshot()[0].id).toBe("job");
});
it("does not replace a newer observed terminal job with an older resource", () => {
  const jobs = new JobRegistry();
  jobs.observe({
    id: "j",
    attempts: 1,
    kind: "export",
    version: 3,
    status: "succeeded",
  });
  jobs.observe({
    id: "j",
    attempts: 1,
    kind: "export",
    version: 2,
    status: "running",
  });
  expect(jobs.snapshot()[0]).toMatchObject({ version: 3, status: "succeeded" });
});
it("keeps job status separate from a resource that references the job", () => {
  const jobs = new JobRegistry();
  jobs.observe({
    id: "j",
    attempts: 1,
    kind: "mcp_connection",
    version: 3,
    status: "succeeded",
  });
  jobs.observe({ id: "connection", job_id: "j", version: 7, status: "ready" });
  expect(jobs.snapshot()[0]).toMatchObject({ version: 3, status: "succeeded" });
});
it("applies ordered job events after an accepted request", () => {
  const jobs = new JobRegistry();
  jobs.observe({ job_id: "j", status: "queued" });
  jobs.observe({ job_id: "j", version: 4, status: "succeeded" });
  jobs.observe({ job_id: "j", version: 3, status: "running" });
  expect(jobs.snapshot()[0]).toMatchObject({ version: 4, status: "succeeded" });
});

it("omits session cleanup from activity when receiving job records and events", () => {
  const jobs = new JobRegistry();
  jobs.observe({
    job_id: "cleanup",
    kind: "session_delete",
    status: "queued",
    version: 1,
  });
  jobs.observe({
    id: "cleanup",
    kind: "session_delete",
    attempts: 1,
    status: "succeeded",
    version: 3,
  });
  jobs.observe({ job_id: "export", status: "queued" });
  expect(jobs.snapshot().map((job) => job.id)).toEqual(["export"]);
});

it("does not invent queued work from a resource referring to a job that has not been observed", () => {
  const jobs = new JobRegistry();
  jobs.observe({ items: [
    { id: "copy", job_id: "finished-copy", kind: "snapshot", version: 3, status: "ready" },
    { id: "connection", job_id: "other-job", version: 4, status: "ready" },
    { id: "valid", attempts: 1, kind: "export", version: 3, status: "succeeded" },
  ] });
  expect(jobs.snapshot().map((job) => [job.id, job.status])).toEqual([["valid", "succeeded"]]);
});
