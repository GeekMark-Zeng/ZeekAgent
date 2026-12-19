// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { SessionTitleUsage } from "../../apps/studio/src/features/conversation/SessionTitleUsage";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";

afterEach(cleanup);

it("displays separate title usage from the background job only", async () => {
  const context = clientContext();
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <SessionTitleUsage sessionId="s1" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.queryByText("Title generation usage")).toBeNull();
  await act(async () => {
    context.api.acceptSessionStart({
      session: { id: "s1" },
      run: { run_id: "r1" },
      title_job_id: "title-job",
    });
    context.api.set(
      "getSessionTitleJob",
      { path: { session_id: "s1" } },
      {
        id: "title-job",
        status: "succeeded",
        result: { usage: { total_tokens: null } },
      },
    );
  });
  expect(screen.getByText("Title generation usage")).toBeTruthy();
  expect(view.container.textContent).toContain('"total_tokens": null');
  expect(view.container.textContent).toContain("Separate from run usage.");
  await act(async () => context.api.clear());
  expect(screen.queryByText("Title generation usage")).toBeNull();
});
