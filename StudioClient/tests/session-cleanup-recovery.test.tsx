// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SessionNavigation } from "../src/features/conversation/SessionNavigation";
import { WorkspaceManager } from "../src/features/workspaces/WorkspaceManager";
import { JobMonitor } from "../src/features/shared/JobMonitor";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

beforeEach(() =>
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  ),
);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

function context() {
  const value = clientContext({
    connected: false,
    dialog: {
      operation: "listWorkspaces",
      initial: { tab: "Deleted sessions" },
    },
  });
  value.api.set(
    "listSessions",
    { query: { deleted: true } },
    {
      items: [
        {
          id: "hidden-session",
          title: "A failed cleanup",
          deleted_at: "2026-10-15",
          deletion_job_id: "cleanup-job",
          version: 4,
        },
      ],
    },
  );
  value.api.set(
    "getJob",
    { path: { job_id: "cleanup-job" } },
    { id: "cleanup-job", kind: "session_delete", status: "failed", version: 3 },
  );
  value.api.set(
    "listJobOperations",
    { path: { job_id: "cleanup-job" } },
    { items: [] },
  );
  return value;
}

it("keeps a cleanup entry available when ordinary session rows are empty", () => {
  const value = context();
  render(
    <PreferencesProvider>
      <ClientTestContext value={value}>
        <SessionNavigation workspaces={[]} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Session cleanup" }));
  expect(value.openAction).toHaveBeenCalledWith({
    operation: "listWorkspaces",
    initial: { tab: "Deleted sessions" },
  });
});

it("opens hidden sessions directly and exposes the failed cleanup without another delete", () => {
  const value = context();
  const mutate = vi.spyOn(value.api, "mutate");
  render(
    <PreferencesProvider>
      <ClientTestContext value={value}>
        <WorkspaceManager />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen
      .getByRole("tab", { name: "Deleted sessions" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  expect(screen.getByText("Cleanup failed")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "View cleanup" }));
  expect(value.openAction).toHaveBeenCalledWith({
    operation: "deleteSession",
    options: { path: { session_id: "hidden-session" } },
  });
  expect(mutate).not.toHaveBeenCalled();
});

it("shows a visible continuation label and resumes the existing cleanup identity", () => {
  const value = context();
  render(
    <PreferencesProvider>
      <ClientTestContext value={value}>
        <JobMonitor id="cleanup-job" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByText(
      "Cleanup failed. The session stays in Session cleanup so you can inspect and continue it.",
    ),
  ).toBeTruthy();
  const button = screen.getByRole("button", { name: "Continue cleanup" });
  expect(button.querySelector(".sr-only")).toBeNull();
  fireEvent.click(button);
  expect(value.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "resumeJob",
      options: {
        path: { job_id: "cleanup-job" },
        headers: { "If-Match": '"3"' },
      },
    }),
  );
});

it("refreshes cached cleanup state when the hidden session list is reopened", async () => {
  const value = context();
  value.connected = true;
  value.api.set(
    "getJob",
    { path: { job_id: "cleanup-job" } },
    {
      id: "cleanup-job",
      kind: "session_delete",
      status: "queued",
      version: 2,
    },
  );
  vi.spyOn(value.api, "read").mockImplementation(
    async (operation, options = {}, force) => {
      if (operation === "getJob" && force)
        value.api.set(operation, options, {
          id: "cleanup-job",
          kind: "session_delete",
          status: "failed",
          version: 3,
        });
      return value.api.snapshot(value.api.key(operation, options)).data;
    },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={value}>
        <WorkspaceManager />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(await screen.findByText("Cleanup failed")).toBeTruthy();
  expect(screen.queryByText("Cleanup in progress")).toBeNull();
});
