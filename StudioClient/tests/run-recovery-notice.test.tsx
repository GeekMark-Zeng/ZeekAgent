// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RunRecoveryNotice } from "../src/features/conversation/RunRecoveryNotice";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../src/state/records";

const bridge = vi.hoisted(() => ({ uploadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function mount(items: RecordValue[], next_cursor: string | null = null) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set(
    "listRunOperations",
    { path: { run_id: "r1" } },
    { items, next_cursor },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <RunRecoveryNotice
          session={{ id: "s1" }}
          run={{
            id: "r1",
            version: 4,
            generation: 2,
            checkpoint_sync: "confirmed",
            checkpoint_ref: { checkpoint_id: "c1" },
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}

it("blocks resume until uncertain effects are reconciled using versioned evidence", async () => {
  const context = mount([
    {
      id: "op1",
      version: 3,
      status: "unknown",
      action_digest: "sha256:action",
      normalized_action: { command: "build" },
    },
  ]);
  expect(
    (screen.getByRole("button", { name: "Resume run" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  bridge.uploadFile.mockResolvedValue({ data: { id: "evidence" } });
  fireEvent.click(
    screen.getByRole("button", { name: "Attach evidence and reconcile" }),
  );
  await waitFor(() =>
    expect(context.openAction).toHaveBeenCalledWith(
      expect.objectContaining({
        operation: "resolveOperation",
        options: {
          path: { operation_id: "op1" },
          headers: { "If-Match": '"3"' },
        },
        initial: expect.objectContaining({
          expected_version: 3,
          action_digest: "sha256:action",
          evidence_artifact_ids: ["evidence"],
        }),
      }),
    ),
  );
});

it("keeps resume disabled until all operation pages are loaded", async () => {
  const context = mount([], "next");
  const list = vi.spyOn(context.api, "list").mockResolvedValue([]);
  const resume = screen.getByRole("button", {
    name: "Resume run",
  }) as HTMLButtonElement;
  expect(resume.disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Load more" }));
  await waitFor(() => expect(resume.disabled).toBe(false));
  expect(list).toHaveBeenCalledWith("listRunOperations", {
    path: { run_id: "r1" },
  });
  fireEvent.click(resume);
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "resumeRun",
      initial: {
        expected_version: 4,
        expected_generation: 2,
        action: "continue",
        checkpoint_ref: { checkpoint_id: "c1" },
      },
    }),
  );
});
