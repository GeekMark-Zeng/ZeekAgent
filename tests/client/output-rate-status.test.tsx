// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { request } from "../../packages/desktop-bridge/channel-client";
import { OutputRateStatus } from "../../apps/studio/src/features/conversation/OutputRateStatus";
import type { ContextStatusView } from "../../apps/studio/src/features/conversation/ContextStatus";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));
beforeEach(() => {
  vi.useFakeTimers();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
  localStorage.clear();
});

const view: ContextStatusView = {
  endpoint: "http://127.0.0.1:8765",
  sessionId: "s1",
  runId: "r1",
  runStatus: "running",
  invocationId: "main",
  invocationStatus: "running",
  agentName: "Main Agent",
  isMain: true,
};
function response(rate: number | null, mode = "realtime") {
  return {
    data: {
      mode,
      tokens_per_second: rate,
      estimated: mode === "realtime",
      sampled_at: new Date().toISOString(),
    },
  } as Awaited<ReturnType<typeof request>>;
}
async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

it("refreshes every second and freezes the final average when the task ends", async () => {
  const client = clientContext();
  const ui = (current: ContextStatusView) => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <OutputRateStatus view={current} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  vi.mocked(request).mockResolvedValue(response(12.34));
  const rendered = render(ui(view));
  await flush();
  expect(screen.getByLabelText(/Live output rate/).textContent).toBe(
    "≈12.3 tok/s",
  );
  expect(request).toHaveBeenCalledTimes(1);
  vi.mocked(request).mockResolvedValue(response(24));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1000);
  });
  expect(screen.getByLabelText(/Live output rate/).textContent).toBe(
    "≈24.0 tok/s",
  );
  expect(request).toHaveBeenCalledTimes(2);
  vi.mocked(request).mockResolvedValue(response(18.75, "average"));
  rendered.rerender(
    ui({ ...view, runStatus: "succeeded", invocationStatus: "succeeded" }),
  );
  await flush();
  expect(screen.getByLabelText(/Average output rate/).textContent).toBe(
    "18.8 tok/s",
  );
  const calls = vi.mocked(request).mock.calls.length;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10000);
  });
  expect(request).toHaveBeenCalledTimes(calls);
});

it("never shows a late main-Agent response in a child or another conversation", async () => {
  const client = clientContext();
  let finishMain!: (value: Awaited<ReturnType<typeof request>>) => void;
  vi.mocked(request).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finishMain = resolve;
      }),
  );
  const ui = (current?: ContextStatusView) => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <OutputRateStatus view={current} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const rendered = render(ui(view));
  vi.mocked(request).mockResolvedValue(response(7.5));
  rendered.rerender(
    ui({
      ...view,
      isMain: false,
      invocationId: "child",
      agentName: "developer",
    }),
  );
  await flush();
  expect(request).toHaveBeenLastCalledWith("getRunOutputRate", {
    path: { run_id: "r1" },
    query: { invocation_id: "child" },
  });
  await act(async () => {
    finishMain(response(99));
  });
  expect(screen.getByLabelText(/developer/).textContent).toBe("≈7.5 tok/s");
  client.selectedSessionId = "s2";
  rendered.rerender(ui(view));
  expect(screen.getByLabelText(/Live output rate/).textContent).toBe("— tok/s");
});

it("shows unavailable for failed or missing measurements and preserves a real zero", async () => {
  const client = clientContext();
  vi.mocked(request).mockRejectedValueOnce(new Error("offline"));
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <OutputRateStatus view={view} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await flush();
  expect(screen.getByLabelText(/Live output rate/).textContent).toBe("— tok/s");
  vi.mocked(request).mockResolvedValue(response(0));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1000);
  });
  expect(screen.getByLabelText(/Live output rate/).textContent).toBe(
    "≈0.0 tok/s",
  );
  vi.mocked(request).mockResolvedValue(response(null));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1000);
  });
  expect(screen.getByLabelText(/Live output rate/).textContent).toBe("— tok/s");
});
