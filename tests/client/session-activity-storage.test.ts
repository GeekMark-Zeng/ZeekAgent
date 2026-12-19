// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import { SessionActivityRegistry } from "../../packages/client-core/conversation/session-activity";

afterEach(() => localStorage.clear());
const run = {
  id: "run", session_id: "session", status: "running", version: 2, generation: 1,
  created_at: "2026-11-08T00:00:00Z",
};

it("reconciles completion after reconnect and preserves read state across restarts and service scopes", () => {
  const first = new SessionActivityRegistry();
  first.useConnection("managed:profile-a");
  first.observe(run);
  const restarted = new SessionActivityRegistry();
  restarted.useConnection("managed:profile-a");
  expect(restarted.pendingRun("session")).toBe("run");
  restarted.observe({ ...run, status: "succeeded", version: 3 });
  expect(restarted.snapshot("session")?.unread).toBe(true);
  const reloaded = new SessionActivityRegistry();
  reloaded.useConnection("managed:profile-a");
  expect(reloaded.snapshot("session")?.unread).toBe(true);
  reloaded.view("session");
  reloaded.useConnection("managed:profile-b");
  expect(reloaded.snapshot("session")).toBeUndefined();
  reloaded.view("");
  reloaded.useConnection("managed:profile-a");
  expect(reloaded.snapshot("session")?.unread).toBe(false);
  reloaded.observe({ ...run, status: "succeeded", version: 3 });
  expect(reloaded.snapshot("session")?.unread).toBe(false);
});

it("does not flag old history as unread or let an older run replace the latest activity", () => {
  const activity = new SessionActivityRegistry();
  activity.observe({ ...run, status: "succeeded", version: 3 });
  expect(activity.snapshot("session")?.unread).toBe(false);
  activity.observe({ ...run, id: "new-run", created_at: "2026-11-08T01:00:00Z" });
  activity.observe({ ...run, status: "failed", version: 20 });
  expect(activity.snapshot("session")).toMatchObject({ runId: "new-run", status: "running", unread: false });
});
