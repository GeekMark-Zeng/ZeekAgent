// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../packages/desktop-bridge/channel-client";
import { useRunActivity } from "../../apps/studio/src/features/conversation/use-run-activity";
import { CompactConversationMessages } from "../../apps/studio/src/features/conversation/CompactConversationMessages";
import { OutputRateStatus } from "../../apps/studio/src/features/conversation/OutputRateStatus";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../../packages/client-core/records";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
  localStorage.clear();
});

const run = { id: "run", turn_id: "turn", generation: 1, status: "running" };
const owners = {
  main: { id: "main", run_id: "run", status: "running" },
  child: { id: "child", parent_id: "main", run_id: "run", status: "running" },
};
const answer = {
  id: "progress",
  turn_id: "turn",
  invocation_id: "main",
  role: "assistant",
  status: "completed",
  content_blocks: [{ type: "text", text: "The initial checks passed." }],
};

function ActivityTranscript(props: Parameters<typeof useRunActivity>[0]) {
  const liveActivity = useRunActivity(props);
  return (
    <CompactConversationMessages
      {...props}
      activeTools={props.activeTools || []}
      liveActivity={liveActivity}
    />
  );
}

function setup(activity: RecordValue, language = "en") {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language }));
  const client = clientContext();
  client.api.set(
    "getRunOutputRate",
    { path: { run_id: "run" } },
    {
      run_id: "run",
      mode: "realtime",
      sampled_at: new Date().toISOString(),
      model_activity: activity,
    },
  );
  const ui = (rows: RecordValue[], selected = "", status = "running") => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ActivityTranscript
          run={{ ...run, status }}
          messages={rows}
          invocations={owners}
          invocationId={selected}
          streamState="live"
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(ui([answer]));
  return {
    client,
    update: (
      rows: RecordValue[] = [answer],
      selected = "",
      status = "running",
    ) => view.rerender(ui(rows, selected, status)),
  };
}

it.each([
  ["run", { program: "python" }, "\u6267\u884c\u547d\u4ee4"],
  ["read", { directory: "." }, "\u5217\u51fa\u76ee\u5f55"],
  ["read", { path: "app.py" }, "\u8bfb\u53d6\u6587\u4ef6"],
  ["write", {}, "\u5199\u5165\u6587\u4ef6"],
  ["edit", {}, "\u7f16\u8f91\u6587\u4ef6"],
  ["search_tools", {}, "\u641c\u7d22\u5de5\u5177"],
])("localizes the workspace tool %s in the timeline", (name, data, label) => {
  const { update } = setup({}, "zh-CN");
  update([{
    ...answer,
    content_blocks: [{ type: "tool_call", tool_name: name, tool_call_id: "c", text: JSON.stringify(data) }],
  }, { ...answer, id: "last" }], "", "succeeded");
  expect(document.querySelector(".compact-activity-name")?.textContent).toBe(label);
});

it("shares the footer with live status only on the current assistant reply", () => {
  const { update } = setup({ state: "waiting" });
  const reply = { ...answer, session_id: "s", created_at: "2026-12-26T00:00:00Z" };
  update([reply]);
  const row = screen.getByRole("status").closest(".message-footer");
  expect(row?.querySelector("time")).toBeTruthy();
  expect(row?.querySelector("button")).toBeTruthy();
  update([{ ...reply, turn_id: "previous" }]);
  expect(screen.getByRole("status").closest(".message-footer")).toBeNull();
});

it("displays the actual timeout retry numerator and maximum", () => {
  setup({
    state: "retrying",
    reason: "timeout",
    retry_attempt: 2,
    max_retries: 5,
  });
  expect(screen.getByRole("status", { name: "Run activity" }).textContent).toBe(
    "Service request timed out, retrying (2/5)",
  );
  expect(request).not.toHaveBeenCalled();
});

it.each(["checkpoint", "verification"])(
  "shows child waiting from the actual %s boundary, then clears it",
  (boundary) => {
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    const client = clientContext();
    client.api.set(
      "getRunOutputRate",
      { path: { run_id: "run" } },
      {
        run_id: "run",
        mode: "realtime",
        sampled_at: new Date().toISOString(),
        model_activity: null,
      },
    );
    const waitingRun =
      boundary === "checkpoint"
        ? { ...run, awaiting_children: true }
        : {
            ...run,
            phases: [{ phase: "verify", generation: 1, status: "started" }],
          };
    const tasks = [
      {
        id: "task",
        run_id: "run",
        generation: 1,
        status: "running",
        managed_by: "verification",
      },
    ];
    const ui = (current: RecordValue, selected = "") => (
      <PreferencesProvider>
        <ClientTestContext value={client}>
          <ActivityTranscript
            run={current}
            messages={[answer]}
            invocations={owners}
            tasks={tasks}
            invocationId={selected}
            streamState="live"
          />
        </ClientTestContext>
      </PreferencesProvider>
    );
    const view = render(ui(waitingRun));
    expect(screen.getByRole("status").textContent).toBe(
      "Waiting for sub-agent results...",
    );
    view.rerender(ui(run));
    expect(screen.getByRole("status").textContent).toBe("Running...");
    view.rerender(ui(waitingRun, "child"));
    expect(screen.queryByText("Waiting for sub-agent results...")).toBeNull();
    view.rerender(ui({ ...waitingRun, status: "succeeded" }));
    expect(screen.queryByRole("status")).toBeNull();
    expect(request).not.toHaveBeenCalled();
  },
);

it.each([
  {
    run_id: "old",
    generation: 1,
    status: "running",
    managed_by: "verification",
  },
  {
    run_id: "run",
    generation: 0,
    status: "running",
    managed_by: "verification",
  },
  {
    run_id: "run",
    generation: 1,
    status: "succeeded",
    managed_by: "verification",
  },
  { run_id: "run", generation: 1, status: "running", managed_by: "agent" },
])(
  "does not infer child waiting from unrelated or settled work: %j",
  (task) => {
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    render(
      <PreferencesProvider>
        <ClientTestContext value={clientContext()}>
          <ActivityTranscript
            run={{
              ...run,
              phases: [{ phase: "verify", generation: 1, status: "started" }],
            }}
            messages={[answer]}
            invocations={owners}
            tasks={[task]}
            streamState="live"
          />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    expect(screen.queryByText("Waiting for sub-agent results...")).toBeNull();
  },
);

it("renders the requested Chinese timeout message", () => {
  setup(
    { state: "retrying", reason: "timeout", retry_attempt: 1, max_retries: 3 },
    "zh-CN",
  );
  expect(screen.getByRole("status").textContent).toBe(
    "\u670d\u52a1\u8bf7\u6c42\u8d85\u65f6\uff0c\u6b63\u5728\u91cd\u8bd5(1/3)",
  );
});

it("does not mislabel another retryable failure as a timeout", () => {
  setup({
    state: "retrying",
    reason: "transient_error",
    retry_attempt: 1,
    max_retries: 3,
  });
  expect(screen.getByRole("status").textContent).toBe(
    "Service request failed, retrying (1/3)",
  );
});

it.each([
  ["connection", "Network connection failed, retrying (2/5)"],
  ["service_unavailable", "Service temporarily unavailable, retrying (2/5)"],
  ["rate_limited", "Service rate limit reached, retrying (2/5)"],
])("shows a specific reason and real retry counts for %s", (reason, label) => {
  setup({ state: "retrying", reason, retry_attempt: 2, max_retries: 5 });
  expect(screen.getByRole("status").textContent).toBe(label);
  expect(request).not.toHaveBeenCalled();
});

it("hides cached waiting feedback as soon as the current real reasoning is visible", () => {
  const { update } = setup({ state: "waiting", attempt_id: "current" });
  expect(screen.getByRole("status").textContent).toBe("Running...");
  update([
    {
      ...answer,
      status: "streaming",
      attempt_id: "current",
      content_blocks: [{ type: "reasoning", text: "Observed thinking" }],
    },
  ]);
  expect(screen.queryByRole("status")).toBeNull();
});

it("does not mistake an earlier incomplete stream for output from the next attempt", () => {
  const { update } = setup({ state: "waiting", attempt_id: "new" });
  update([
    {
      ...answer,
      status: "streaming",
      attempt_id: "old",
      content_blocks: [{ type: "reasoning", text: "Old partial output" }],
    },
  ]);
  expect(screen.getByRole("status").textContent).toBe("Running...");
});

it("switches the retry header to real thinking when the retried request starts streaming", () => {
  const { update } = setup({
    state: "retrying",
    reason: "timeout",
    retry_attempt: 1,
    max_retries: 5,
    attempt_id: "current",
  });
  update([
    {
      ...answer,
      status: "streaming",
      attempt_id: "current",
      content_blocks: [
        { type: "reasoning", block_id: "thinking", text: "Observed thinking" },
      ],
    },
  ]);
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByRole("button", { name: "Thinking..." })).toBeTruthy();
  expect(document.querySelectorAll(".compact-activity")).toHaveLength(1);
});

it("does not carry the main Agent retry badge into a child panel", () => {
  const { client, update } = setup({
    state: "retrying",
    reason: "timeout",
    retry_attempt: 2,
    max_retries: 3,
  });
  update([answer], "child");
  expect(screen.queryByText(/retrying/)).toBeNull();
  act(() =>
    client.api.set(
      "getRunOutputRate",
      {
        path: { run_id: "run" },
        query: { invocation_id: "child" },
      },
      {
        run_id: "run",
        invocation_id: "child",
        mode: "realtime",
        sampled_at: new Date().toISOString(),
        model_activity: {
          state: "retrying",
          reason: "timeout",
          retry_attempt: 1,
          max_retries: 3,
        },
      },
    ),
  );
  expect(screen.getByRole("status").textContent).toBe(
    "Service request timed out, retrying (1/3)",
  );
});

it("removes the badge at completion and does not add a message or request", () => {
  const { update } = setup({
    state: "retrying",
    reason: "timeout",
    retry_attempt: 3,
    max_retries: 3,
  });
  const messages = [answer];
  update(messages, "", "succeeded");
  expect(screen.queryByRole("status")).toBeNull();
  expect(messages).toEqual([answer]);
  expect(request).not.toHaveBeenCalled();
});

it("ignores stale retry telemetry after progress updates become unavailable", () => {
  const { client } = setup({
    state: "retrying",
    reason: "timeout",
    retry_attempt: 1,
    max_retries: 3,
  });
  act(() =>
    client.api.set(
      "getRunOutputRate",
      { path: { run_id: "run" } },
      {
        run_id: "run",
        mode: "realtime",
        sampled_at: new Date(Date.now() - 6000).toISOString(),
        model_activity: {
          state: "retrying",
          reason: "timeout",
          retry_attempt: 1,
          max_retries: 3,
        },
      },
    ),
  );
  expect(screen.getByRole("status").textContent).toBe("Running...");
});

it("shares existing output-rate polling instead of introducing another timer or request", async () => {
  vi.useFakeTimers();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext();
  vi.mocked(request).mockResolvedValue({
    data: {
      run_id: "run",
      mode: "realtime",
      estimated: true,
      tokens_per_second: 0,
      sampled_at: new Date().toISOString(),
      model_activity: { state: "waiting" },
    },
  } as Awaited<ReturnType<typeof request>>);
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ActivityTranscript
          run={run}
          messages={[answer]}
          invocations={owners}
        />
        <OutputRateStatus
          view={{
            endpoint: client.endpoint,
            sessionId: "s1",
            runId: "run",
            runStatus: "running",
            invocationId: "main",
            invocationStatus: "running",
            agentName: "Main Agent",
            isMain: true,
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await act(async () => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByRole("status").textContent).toBe("Running...");
  expect(request).toHaveBeenCalledTimes(1);
  await act(async () => vi.advanceTimersByTimeAsync(1000));
  expect(request).toHaveBeenCalledTimes(2);
});

it("updates the existing tool label while waiting and retains retries after completion", () => {
  const { client, update } = setup({ state: "waiting", attempt_id: "next" });
  const tool = {
    ...answer,
    id: "tool",
    content_blocks: [
      {
        type: "tool_call",
        tool_name: "read_file",
        tool_call_id: "call",
      },
    ],
  };
  const result = {
    ...answer,
    id: "result",
    role: "tool",
    content_blocks: [
      {
        type: "tool_result",
        tool_name: "read_file",
        tool_call_id: "call",
        text: "Read result",
      },
    ],
  };
  update([tool, result]);
  expect(document.querySelectorAll(".compact-activity")).toHaveLength(1);
  fireEvent.click(
    screen.getByRole("button", { name: "Tool activity: Running..." }),
  );
  expect(screen.getByText("Read result")).toBeTruthy();
  const retry = {
    ...answer,
    id: "retry",
    role: "system",
    content_blocks: [
      {
        type: "text",
        data: {
          kind: "model_retry",
          request_id: "request",
          retry_attempt: 1,
          max_retries: 5,
          reason: "timeout",
        },
      },
    ],
  };
  act(() =>
    client.api.set(
      "getRunOutputRate",
      { path: { run_id: "run" } },
      {
        run_id: "run",
        mode: "realtime",
        sampled_at: new Date().toISOString(),
        model_activity: {
          state: "retrying",
          invocation_id: "main",
          request_id: "request",
          retry_attempt: 1,
          max_retries: 5,
          reason: "timeout",
        },
      },
    ),
  );
  update([tool, result, retry]);
  expect(document.querySelectorAll(".compact-activity")).toHaveLength(1);
  expect(screen.getByRole("status").textContent).toBe(
    "Service request timed out, retrying (1/5)",
  );
  expect(
    screen.getByText("Service request timed out, retry scheduled (1/5)"),
  ).toBeTruthy();
  update(
    JSON.parse(JSON.stringify([tool, result, retry, answer])),
    "",
    "succeeded",
  );
  expect(screen.queryByRole("status")).toBeNull();
  expect(
    screen.getByText("Service request timed out, retry scheduled (1/5)"),
  ).toBeTruthy();
  expect(screen.getByText("The initial checks passed.")).toBeTruthy();
  expect(request).not.toHaveBeenCalled();
});
