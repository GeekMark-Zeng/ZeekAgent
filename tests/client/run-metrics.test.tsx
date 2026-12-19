// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import {
  inputParts,
  UsageDetails,
} from "../../apps/studio/src/features/conversation/RunMetrics";
import { ContextPanel } from "../../apps/studio/src/features/conversation/ContextPanel";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

const latest = {
  conversation_tokens: 1000,
  tool_result_tokens: 350,
  system_tokens: 250,
  project_tokens: 100,
  tool_tokens: 500,
  response_format_tokens: 50,
};

const usage = {
  run_id: "run1",
  harness_mode: "sim",
  harness_mode_source: "workspace",
  requests: 6,
  usage: {
    input_tokens: 10000,
    output_tokens: 100,
    total_tokens: 10100,
    cache_read_tokens: 3000,
    reasoning_tokens: 40,
    estimated: true,
    cost_amount: 99,
    currency: "USD",
  },
  actor: {
    main: { requests: 5, input_tokens: 7500, output_tokens: 75 },
    child: { requests: 1, input_tokens: 2500, output_tokens: 25 },
  },
  activity: {
    intent: { requests: 1, input_tokens: 300, output_tokens: 5 },
    verification: { requests: 1, input_tokens: 2500, output_tokens: 25 },
    implementation: { requests: 4, input_tokens: 7200, output_tokens: 70 },
  },
  latest_input: latest,
  working_context: {
    pinned: 2,
    archived: 3,
    protected_groups: 7,
    reclaimable_tokens_estimate: 700,
    reclaimable_sources: 480,
    reclaimable_exploration: 220,
    reclaimable_discussion: 0,
    saved_tokens_estimate: 300,
    last_action: "summarize",
  },
};

function mount({
  panel = false,
  session = "s1",
  runId = "run1",
  observed = false,
} = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext({
    connected: false,
    selectedSessionId: session,
    dialog: {
      operation: "getSessionContextWindow",
      options: { path: { session_id: "s1" } },
    },
  });
  client.api.set(
    "getSessionContextWindow",
    { path: { session_id: "s1" } },
    {
      session_id: "s1",
      context_epoch: 3,
      context_version: 1,
      run_id: runId,
      status: "ready",
      estimated_input_tokens: 8142,
      input_capacity_tokens: 92000,
      remaining_tokens: 83858,
    },
  );
  client.api.set("getRunMetrics", { path: { run_id: runId } }, usage);
  if (observed) {
    client.api.set(
      "getSessionContext",
      { path: { session_id: "s1" } },
      {
        session_id: "s1",
        id: "window",
        context_epoch: 3,
        version: 1,
        message_sources: [
          { id: "archive", version: 2, digest: "first" },
          { id: "held", version: 1, digest: "old" },
        ],
        diagnostics: [
          {
            code: "working_context",
            details: {
              source_states: {
                0: "duplicate_result",
                1: "pinned",
                2: "archive",
              },
            },
          },
        ],
      },
    );
    for (const [id, version, digest, value] of [
      ["archive", 2, "first", "--------\nVerified source text."],
      ["held", 1, "different", "Unrelated newer text."],
    ] as const) {
      client.api.set(
        "getMessage",
        { path: { message_id: id } },
        {
          id,
          session_id: "s1",
          version,
          role: "tool",
          content_digest: digest,
          content_blocks: [{ type: "tool_result", text: value }],
        },
      );
    }
  }
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        {panel ? <ContextPanel sessionId="s1" /> : <ActionDialog />}
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return client;
}

it("separates each nested input category exactly once", () => {
  const parts = inputParts(latest);
  expect(parts.map((p) => p.value)).toEqual([650, 350, 500, 150, 100, 50]);
  expect(parts.reduce((sum, p) => sum + (p.value ?? 0), 0)).toBe(1800);
});

it("keeps inclusive legacy categories when breakdowns are unavailable", () => {
  const parts = inputParts({ system_tokens: 15, conversation_tokens: 35 });
  expect(parts.map((p) => p.value)).toEqual([35, null, 15, null]);
});

it("opens the current task from the existing context action with separate usage tables", () => {
  const client = mount();
  const dialog = screen.getByRole("dialog", { name: "Context and usage" });
  expect(within(dialog).getByText("10,100")).toBeTruthy();
  expect(within(dialog).getByText(/Sim.*Workspace setting/)).toBeTruthy();
  expect(within(dialog).getByText("~1,800 tokens")).toBeTruthy();
  expect(within(dialog).getByText(/8,142.*92,000/)).toBeTruthy();
  expect(within(dialog).queryByText(/USD/)).toBeNull();
  fireEvent.click(screen.getByText("Usage by agent and activity"));
  const tables = within(dialog).getAllByRole("table");
  expect(tables).toHaveLength(2);
  expect(within(tables[0]).getByText("7,500")).toBeTruthy();
  expect(within(tables[1]).getByText("7,200")).toBeTruthy();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(client.closeDialog).toHaveBeenCalledOnce();
});

it("shows a lower bound and the reporting fraction when a provider receipt is missing", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const partial = {
    total_tokens: { known_sum: 8978932, reported_requests: 109 },
    input_tokens: { known_sum: 8818932, reported_requests: 109 },
    cache_read_tokens: { known_sum: 0, reported_requests: 98 },
  };
  render(
    <PreferencesProvider>
      <UsageDetails
        data={{
          requests: 110,
          usage: { total_tokens: null },
          partial_usage: partial,
          actor: { main: { requests: 110, partial_usage: partial } },
        }}
      />
    </PreferencesProvider>,
  );
  const card = screen.getByRole("region", { name: "Task totals" });
  expect(within(card).getByText("\u2265 8,978,932")).toBeTruthy();
  expect(within(card).getByText(/109 \/ 110/)).toBeTruthy();
  expect(within(card).getByText("\u2265 0")).toBeTruthy();
  fireEvent.click(within(card).getByText("Usage by agent and activity"));
  expect(within(card).getAllByText("\u2265 8,818,932")).toHaveLength(2);
});

it("presents reversible working context within the session panel", () => {
  mount({ panel: true });
  const card = screen.getByRole("region", { name: "Working context" });
  expect(within(card).getByText("Summarized by the agent")).toBeTruthy();
  expect(within(card).getByText("300")).toBeTruthy();
});

it("orders the recoverable source categories without displaying empty groups", () => {
  mount({ panel: true });
  const card = screen.getByRole("region", { name: "Working context" });
  fireEvent.click(within(card).getByText("What can be archived?"));
  const group = within(card).getByLabelText("Estimated reclaimable tokens");
  expect([...group.querySelectorAll("dt")].map((item) => item.textContent)).toEqual([
    "File and artifact reads", "Directory and search results",
  ]);
  expect(within(group).getByText("~480")).toBeTruthy();
  expect(within(group).getByText("~220")).toBeTruthy();
  expect(within(group).queryByText("Earlier replies")).toBeNull();
});

it("opens archived originals only on demand from the exact observed input", () => {
  mount({ panel: true, observed: true });
  expect(screen.queryByText("Verified source text.")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: /Archived observations/ }),
  );
  expect(screen.getByText("Repeated result")).toBeTruthy();
  expect(screen.getByText("Verified source text.")).toBeTruthy();
  const toggle = screen.getByText("View original text").parentElement!;
  expect(toggle.querySelector("pre")).toBeNull();
  toggle.setAttribute("open", "");
  fireEvent(toggle, new Event("toggle"));
  expect(toggle.querySelector("pre")?.textContent).toBe(
    "--------\nVerified source text.",
  );
});

it("never substitutes a newer message for an earlier retained source", () => {
  mount({ panel: true, observed: true });
  fireEvent.click(screen.getByRole("button", { name: /Retained sources/ }));
  expect(screen.getByText(/source has changed since capture/)).toBeTruthy();
  expect(screen.queryByText("Unrelated newer text.")).toBeNull();
});

it("does not retain a modal across selected sessions", () => {
  const client = mount({ session: "s2" });
  expect(client.closeDialog).toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("ignores counters bound to another run after a transition", () => {
  mount({ runId: "run2" });
  expect(screen.queryByText("10,100")).toBeNull();
});
