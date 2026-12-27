// @vitest-environment jsdom
import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { SessionNavigation } from "../../apps/studio/src/features/conversation/SessionNavigation";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { EventRefresh } from "../../packages/client-core/events/event-refresh";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { ServiceEvent } from "../../packages/client-sdk/protocol";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

function setup() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    connected: false,
    selectedSessionId: "other",
  });
  context.api.set(
    "listSessions",
    { query: {} },
    {
      items: [
        { id: "task", title: "Background task", active_run_id: "run" },
        { id: "other", title: "Viewed task" },
      ],
    },
  );
  context.api.set(
    "getRun",
    { path: { run_id: "run" } },
    {
      id: "run",
      session_id: "task",
      status: "running",
      version: 2,
      generation: 1,
    },
  );
  const refresh = new EventRefresh(context.api);
  const content = () => (
    <PreferencesProvider>
      <ClientTestContext value={{ ...context }}>
        <SessionNavigation workspaces={[]} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(content());
  return {
    context,
    show: (id: string) => {
      context.selectedSessionId = id;
      view.rerender(content());
    },
    event: (status: string, version: number, generation = 1) =>
      act(() => {
        refresh.accept({
          type: status === "succeeded" ? "run.finished" : "run.status",
          event_id: `event-${version}`,
          sequence: version,
          timestamp: new Date(version * 1000).toISOString(),
          session_id: "task",
          run_id: "run",
          generation,
          payload: { status, version },
        } satisfies ServiceEvent);
        refresh.dispose();
      }),
    task: () => within(screen.getByRole("group", { name: "Background task" })),
  };
}

it("shows a spinner while running and an unread dot only until the completed session is viewed", () => {
  const app = setup();
  expect(app.task().getByRole("progressbar", { name: "Running" })).toBeTruthy();
  app.event("succeeded", 3);
  expect(app.task().queryByLabelText("Running")).toBeNull();
  expect(app.task().getByLabelText("Completed, unread")).toBeTruthy();
  app.show("task");
  expect(app.task().queryByLabelText("Completed, unread")).toBeNull();
  app.show("other");
  app.event("succeeded", 3);
  expect(app.task().queryByLabelText("Completed, unread")).toBeNull();
});

it.each([["failed", "Task incomplete, unread"], ["cancelled", "Cancelled, unread"]])(
  "does not announce a %s session as completed",
  (status, label) => {
    const app = setup();
    app.event(status, 3);
    expect(app.task().getByLabelText(label)).toBeTruthy();
    app.show("task");
    expect(app.task().queryByLabelText(label)).toBeNull();
  },
);

it("does not mark the displayed result unread and ignores late completion from a previous generation", () => {
  const app = setup();
  app.show("task");
  app.event("succeeded", 3);
  app.show("other");
  expect(app.task().queryByLabelText("Completed, unread")).toBeNull();
  app.event("running", 5, 2);
  app.event("succeeded", 3, 1);
  expect(app.task().getByLabelText("Running")).toBeTruthy();
  app.event("paused", 6, 2);
  expect(app.task().queryByLabelText("Running")).toBeNull();
  expect(app.task().queryByLabelText("Completed, unread")).toBeNull();
});
