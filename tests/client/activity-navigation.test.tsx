// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { JobRegistry } from "../../packages/client-core/job-registry";
import { request } from "../../packages/desktop-bridge/channel-client";
import { ActivityPage } from "../../apps/studio/src/features/activity/ActivityPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));

afterEach(() => {
  vi.resetAllMocks();
  cleanup();
  localStorage.clear();
});

function showActivity() {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  context.api.set("listApprovals", { query: { status: "pending" } }, { items: [] });
  for (const status of ["running", "waiting_approval", "queued", "succeeded", "recovery_required"]) {
    context.api.jobs.observe({ job_id: `id-${status}`, status, version: 1 });
  }
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActivityPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}

it("shows only the jobs counted by a shortcut and follows later job status changes", () => {
  const { api } = showActivity();
  fireEvent.click(screen.getByRole("button", { name: /3 Active jobs/ }));
  expect(screen.getByRole("tab", { name: "Jobs", selected: true })).toBeTruthy();
  for (const status of ["queued", "running", "waiting_approval"]) {
    expect(screen.getByText(`id-${status}`)).toBeTruthy();
  }
  expect(screen.queryByText("id-succeeded")).toBeNull();
  expect(screen.queryByText("id-recovery_required")).toBeNull();
  act(() => api.jobs.observe({ job_id: "id-running", status: "succeeded", version: 2 }));
  expect(screen.getByRole("button", { name: /2 Active jobs/ })).toBeTruthy();
  expect(screen.queryByText("id-running")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /1 Recovery required/ }));
  expect(screen.getByText("id-recovery_required")).toBeTruthy();
  expect(screen.queryByText("id-queued")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show all jobs" }));
  expect(screen.getByText("id-succeeded")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /0 Pending approvals/ }));
  expect(screen.getByRole("tab", { name: "Approvals", selected: true })).toBeTruthy();
});

it("explains an empty job search without claiming there are no observed jobs", () => {
  showActivity();
  fireEvent.click(screen.getByRole("tab", { name: "Jobs" }));
  const search = screen.getByPlaceholderText("Search jobs…");
  fireEvent.change(search, { target: { value: "unmatched query" } });
  expect(screen.getByText("No matching jobs.")).toBeTruthy();
  expect(screen.queryByText("No jobs observed for this service yet.")).toBeNull();
  fireEvent.change(search, { target: { value: "" } });
  expect(screen.getByText("id-running")).toBeTruthy();
  expect(screen.queryByText("No matching jobs.")).toBeNull();
});

it("moves keyboard focus and tab selection together in the activity bar", () => {
  showActivity();
  const approvals = screen.getByRole("tab", { name: "Approvals" });
  approvals.focus();
  fireEvent.keyDown(approvals, { key: "ArrowRight" });
  const jobs = screen.getByRole("tab", { name: "Jobs", selected: true });
  expect(document.activeElement).toBe(jobs);
  fireEvent.keyDown(jobs, { key: "Home" });
  expect(document.activeElement).toBe(approvals);
  expect(approvals.getAttribute("aria-selected")).toBe("true");
});

it("reconciles restored active jobs on opening Activity without reloading finished or fresh work", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const origin = "studio:managed:activity";
  const previous = new JobRegistry();
  previous.useConnection(origin);
  previous.observe({ job_id: "copy", status: "queued" });
  previous.observe({ job_id: "done", status: "succeeded", version: 3 });

  const context = clientContext();
  context.api.set("listApprovals", { query: { status: "pending" } }, { items: [] });
  context.api.jobs.useConnection(origin);
  context.api.jobs.observe({ job_id: "in-progress", status: "running", version: 2 });
  vi.mocked(request).mockResolvedValue({
    status: 200,
    headers: {},
    data: { id: "copy", kind: "working_copy", status: "succeeded", version: 3, attempts: 1 },
  });
  const content = (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActivityPage />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const { unmount } = render(content);
  await waitFor(() => expect(screen.getByRole("button", { name: /1 Active jobs/ })).toBeTruthy());
  fireEvent.click(screen.getByRole("button", { name: /1 Active jobs/ }));
  expect(screen.getByText("in-progress")).toBeTruthy();
  expect(screen.queryByText("copy")).toBeNull();
  unmount();
  render(content);
  expect(request).toHaveBeenCalledExactlyOnceWith("getJob", { path: { job_id: "copy" } });
});

it("opens a job by ID from its real status, without an intermediate queued entry", async () => {
  const context = showActivity();
  vi.mocked(request).mockResolvedValue({
    status: 200, headers: {}, data: { id: "report", kind: "export", status: "succeeded", attempts: 1, version: 3 },
  });
  fireEvent.click(screen.getByRole("button", { name: /3 Active jobs/ }));
  fireEvent.change(screen.getByRole("textbox", { name: "Job ID" }), { target: { value: " report " } });
  fireEvent.click(screen.getByRole("button", { name: "Track job" }));
  expect(context.api.jobs.snapshot().find(job => job.id === "report")).toBeUndefined();
  expect(await screen.findByRole("button", { name: /report/, expanded: true })).toBeTruthy();
  expect(context.api.jobs.snapshot().find(job => job.id === "report")?.status).toBe("succeeded");
  expect(request).toHaveBeenCalledExactlyOnceWith("getJob", { path: { job_id: "report" } });
});

it("does not turn a rejected job lookup into a queued job", async () => {
  vi.mocked(request).mockRejectedValue(new Error("Unknown job"));
  const context = showActivity();
  fireEvent.click(screen.getByRole("tab", { name: "Jobs" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Job ID" }), { target: { value: "unknown-job" } });
  fireEvent.click(screen.getByRole("button", { name: "Track job" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith("getJob", { path: { job_id: "unknown-job" } }));
  expect(context.api.jobs.snapshot().map((job) => job.id)).not.toContain("unknown-job");
  expect(screen.getByRole("button", { name: /3 Active jobs/ })).toBeTruthy();
  expect((await screen.findByRole("alert")).textContent).toContain("Unknown job");
});

it("shows a stale status warning if an interrupted job cannot be refreshed", async () => {
  const context = clientContext();
  context.api.set("listApprovals", { query: { status: "pending" } }, { items: [] });
  context.api.jobs.observe({ job_id: "pending", status: "running", version: 2 });
  context.api.jobs.markInterrupted();
  vi.mocked(request).mockRejectedValue(new Error("Connection lost"));
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}><ActivityPage /></ClientTestContext>
    </PreferencesProvider>,
  );
  expect(await screen.findByText("Some jobs show their last known status.")).toBeTruthy();
  expect(screen.getByRole("button", { name: /1 Active jobs/ })).toBeTruthy();
});

it("searches by the displayed job name and still accepts its raw identifier", () => {
  const context = showActivity();
  act(() => context.api.jobs.observe({
    id: "unique-copy-id", kind: "working_copy", status: "succeeded", attempts: 1, version: 3,
  }));
  fireEvent.click(screen.getByRole("tab", { name: "Jobs" }));
  const search = screen.getByPlaceholderText("Search jobs…");
  fireEvent.change(search, { target: { value: "working copy preparation" } });
  expect(screen.getByRole("button", { name: /Working copy preparation/ })).toBeTruthy();
  expect(screen.getByText("unique-copy-id")).toBeTruthy();
  fireEvent.change(search, { target: { value: "unique-copy-id" } });
  expect(screen.getByRole("button", { name: /Working copy preparation/ })).toBeTruthy();
});
