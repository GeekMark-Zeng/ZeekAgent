// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RunActivity } from "../src/features/conversation/RunActivity";
import { RunCompletion } from "../src/features/conversation/RunDuration";
import { PreferencesProvider } from "../src/preferences";
import type { ServiceEvent } from "../src/bridge/protocol";
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
});

it("keeps a parent waiting for background subagents active without asking for an answer", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <RunActivity
        run={{
          id: "parent",
          status: "running",
          awaiting_children: true,
          elapsed_ms: 1500,
        }}
        messages={[]}
        streamState="live"
      />
    </PreferencesProvider>,
  );
  expect(screen.getByText("Waiting for subagents")).toBeTruthy();
  expect(screen.getByText("Agent is running")).toBeTruthy();
  expect(screen.queryByText("Waiting for your answer")).toBeNull();
  expect(screen.getByLabelText("Active runtime")).toBeTruthy();
});

it("shows queue waiting separately and starts active runtime only when execution begins", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-10-29T03:00:00Z"));
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const queued = {
    id: "queued",
    status: "queued",
    created_at: "2026-10-28T03:00:00Z",
    updated_at: "2026-10-29T02:58:30Z",
    elapsed_ms: 0,
  };
  const view = (run: typeof queued) => (
    <PreferencesProvider>
      <RunActivity run={run} messages={[]} streamState="live" />
    </PreferencesProvider>
  );
  const { rerender } = render(view(queued));
  expect(screen.getByText("Waiting to start")).toBeTruthy();
  expect(screen.getByLabelText("Queue wait time").textContent).toBe("1m 30s");
  expect(screen.queryByLabelText("Active runtime")).toBeNull();
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.getByLabelText("Queue wait time").textContent).toBe("1m 32s");
  rerender(view({ ...queued, status: "running" }));
  expect(screen.queryByLabelText("Queue wait time")).toBeNull();
  expect(screen.getByLabelText("Active runtime").textContent).toBe("0s");
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.getByLabelText("Active runtime").textContent).toBe("2s");
});

it("does not invent queue duration when the enqueue timestamp is unavailable", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <RunActivity
        run={{ id: "unknown-time", status: "queued", elapsed_ms: 0 }}
        messages={[]}
        streamState="live"
      />
    </PreferencesProvider>,
  );
  expect(screen.getByText("Waiting to start")).toBeTruthy();
  expect(screen.queryByLabelText("Queue wait time")).toBeNull();
  expect(screen.queryByLabelText("Active runtime")).toBeNull();
});

it("preserves accumulated runtime when a mode handoff creates a new execution segment", () => {
  vi.useFakeTimers();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const source = { id: "source", status: "running", elapsed_ms: 61000 };
  const target = {
    id: "target",
    status: "running",
    elapsed_ms: 0,
    prior_elapsed_ms: 63000,
  };
  const view = (run: typeof source) => (
    <PreferencesProvider>
      <RunActivity run={run} messages={[]} streamState="live" />
      <RunCompletion run={run} />
    </PreferencesProvider>
  );
  const { rerender } = render(view(source));
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.getByLabelText("Active runtime").textContent).toBe("1m 03s");
  rerender(view(target));
  expect(screen.getByLabelText("Active runtime").textContent).toBe("1m 03s");
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.getByLabelText("Active runtime").textContent).toBe("1m 05s");
  rerender(view({ ...target, status: "succeeded", elapsed_ms: 2000 }));
  expect(screen.getByLabelText("Completed runtime").textContent).toContain(
    "1m 05s",
  );
});

it("ticks active runtime but freezes it while approval or reconnection is pending", () => {
  vi.useFakeTimers();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const run = { id: "timed", status: "running", elapsed_ms: 61000, version: 1 };
  const view = (status = "running", streamState = "live") => (
    <PreferencesProvider>
      <RunActivity
        run={{ ...run, status }}
        messages={[]}
        streamState={streamState}
      />
    </PreferencesProvider>
  );
  const { rerender } = render(view());
  expect(screen.getByLabelText("Active runtime").textContent).toBe("1m 01s");
  act(() => {
    vi.advanceTimersByTime(2000);
  });
  expect(screen.getByLabelText("Active runtime").textContent).toBe("1m 03s");
  rerender(view("waiting_approval"));
  const paused = screen.getByLabelText("Active runtime").textContent;
  act(() => {
    vi.advanceTimersByTime(4000);
  });
  expect(screen.getByLabelText("Active runtime").textContent).toBe(paused);
  rerender(view("running", "reconnecting"));
  const disconnected = screen.getByLabelText("Active runtime").textContent;
  act(() => {
    vi.advanceTimersByTime(4000);
  });
  expect(screen.getByLabelText("Active runtime").textContent).toBe(
    disconnected,
  );
});
it("shows the executing tool and excludes previous generations and disconnected activity", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const run = { id: "run", status: "running", generation: 2 };
  const activeTools: ServiceEvent[] = [
    {
      event_id: "e",
      sequence: 1,
      timestamp: "",
      type: "tool.execution",
      run_id: "run",
      generation: 2,
      payload: {
        tool_name: "write_file",
        tool_call_id: "c",
        status: "running",
      },
    },
  ];
  const view = (tools: ServiceEvent[], streamState = "live") => (
    <PreferencesProvider>
      <RunActivity
        run={run}
        messages={[]}
        activeTools={tools}
        streamState={streamState}
      />
    </PreferencesProvider>
  );
  const { rerender } = render(view(activeTools));
  expect(screen.getByRole("status").textContent).toContain("Write file");
  rerender(
    view([
      ...activeTools,
      {
        ...activeTools[0],
        event_id: "second",
        payload: {
          tool_name: "read_file",
          tool_call_id: "second",
          status: "running",
        },
      },
    ]),
  );
  expect(screen.getByRole("status").textContent).toContain("2 tools running");
  expect(screen.getByRole("status").textContent).not.toContain("+1");
  rerender(view([{ ...activeTools[0], generation: 1 }]));
  expect(screen.getByRole("status").textContent).not.toContain("Write file");
  rerender(view(activeTools, "disconnected"));
  expect(screen.getByRole("status").textContent).toBe(
    "Run updates unavailable",
  );
});
it("keeps reasoning details in the timeline instead of the composer status", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const messages = [
    {
      turn_id: "turn",
      status: "streaming",
      content_blocks: [{ type: "reasoning" }],
    },
  ];
  const { rerender } = render(
    <PreferencesProvider>
      <RunActivity
        run={{ status: "running", turn_id: "turn" }}
        messages={messages}
      />
    </PreferencesProvider>,
  );
  expect(screen.getByRole("status").textContent).toContain("Agent is running");
  expect(screen.queryByText("Thinking...")).toBeNull();
  expect(screen.queryByText("Writing response")).toBeNull();
  rerender(
    <PreferencesProvider>
      <RunActivity
        run={{ status: "succeeded", turn_id: "turn" }}
        messages={messages}
      />
    </PreferencesProvider>,
  );
  expect(screen.queryByRole("status")).toBeNull();
});
it("distinguishes approval waiting from active thinking and earlier turns", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <RunActivity
        run={{ status: "waiting_approval", turn_id: "turn" }}
        messages={[
          {
            turn_id: "old",
            status: "streaming",
            content_blocks: [{ type: "reasoning" }],
          },
        ]}
      />
    </PreferencesProvider>,
  );
  expect(screen.getByRole("status").textContent).toContain(
    "Waiting for approval",
  );
  expect(screen.queryByText("Thinking...")).toBeNull();
});

it.each(["disconnected", "failed", "reconnecting", "recovering"])(
  "reports unavailable updates instead of running certainty when %s",
  (streamState) => {
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    render(
      <PreferencesProvider>
        <RunActivity
          run={{ status: "running", turn_id: "turn" }}
          messages={[
            {
              turn_id: "turn",
              status: "streaming",
              content_blocks: [{ type: "reasoning" }],
            },
          ]}
          streamState={streamState}
        />
      </PreferencesProvider>,
    );
    expect(screen.getByRole("status").textContent).toBe(
      ["disconnected", "failed"].includes(streamState)
        ? "Run updates unavailable"
        : "Reconnecting to run updates",
    );
    expect(screen.queryByText("Agent is running")).toBeNull();
    expect(screen.queryByText("Thinking...")).toBeNull();
  },
);
