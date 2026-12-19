// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { RunTracePanel } from "../../apps/studio/src/features/conversation/RunTracePanel";
import type { RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

const invocations = [
  { id: "main", kind: "main_agent" },
  {
    id: "child",
    kind: "subagent",
    parent_id: "main",
    agent_ref: "builtin:tester",
  },
];
const messages: RecordValue[] = [
  {
    id: "m1",
    invocation_id: "main",
    content_blocks: [
      {
        type: "tool_call",
        tool_name: "read_file",
        tool_call_id: "c1",
        data: { path: "game.js" },
      },
    ],
  },
  {
    id: "m2",
    invocation_id: "main",
    content_blocks: [
      {
        type: "tool_result",
        tool_name: "read_file",
        tool_call_id: "c1",
        text: "The hidden file result",
        data: { status: "success" },
      },
    ],
  },
  {
    id: "m3",
    invocation_id: "child",
    role: "assistant",
    content_blocks: [{ type: "text", text: "Child report" }],
  },
];

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

function setup(
  rows = messages,
  selectedInvocationId = "",
  contexts: RecordValue[] = [],
  run: RecordValue = { id: "r1" },
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext();
  const component = (selected: string, nextRows = rows) => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <RunTracePanel
          messages={nextRows}
          invocations={invocations}
          events={[]}
          run={run}
          selectedInvocationId={selected}
          contexts={contexts}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(component(selectedInvocationId));
  return {
    ...view,
    select: (selected: string) => view.rerender(component(selected)),
    update: (nextRows: RecordValue[]) =>
      view.rerender(component(selectedInvocationId, nextRows)),
  };
}

it("keeps trace controls without a phase timing section", () => {
  setup(messages, "", [], {
    id: "r1",
    generation: 2,
    phases: [
      {
        phase: "execute",
        generation: 2,
        status: "completed",
        details: { timing: { format: "zeek.phase-timing/1", wall_ms: 10000 } },
      },
    ],
  });
  expect(screen.getByRole("searchbox", { name: "Search trace" })).toBeTruthy();
  expect(screen.queryByText("Stage timings")).toBeNull();
});

it("expands a summary input into its purpose, budget and diagnostics without empty skill lists", () => {
  setup([], "", [
    {
      id: "summary",
      invocation_id: "main",
      model_ref: "provider/model",
      message_ids: ["source"],
      estimated_input_tokens: 4472,
      max_output_tokens: 2048,
      skill_names: [],
      diagnostics: [
        {
          code: "summary_input_projection",
          message: "A structured history summary.",
        },
        {
          code: "context_token_estimate",
          details: {
            tool_names: [],
            tools_parameter_present: true,
            system_tokens: 72,
            conversation_tokens: 4207,
            tool_tokens: 0,
            response_format_tokens: 193,
          },
        },
      ],
    },
  ]);
  fireEvent.click(
    screen.getByRole("button", { name: /^Context assembly.*History summary/ }),
  );
  expect(screen.getByText("provider/model")).toBeTruthy();
  expect(screen.getByText("2048")).toBeTruthy();
  expect(screen.getByText("No tool definitions in this request.")).toBeTruthy();
  expect(screen.getByText("Context diagnostics")).toBeTruthy();
  expect(screen.queryByText("Included skills")).toBeNull();
});

it("filters the trace through the themed category menu and restores all steps", () => {
  setup([
    ...messages,
    {
      id: "user",
      role: "user",
      content_blocks: [{ type: "text", text: "Inspect the game" }],
    },
  ]);
  const trigger = screen.getByRole("button", { name: "Trace category" });
  fireEvent.click(trigger);
  const menu = within(screen.getByRole("listbox", { name: "Trace category" }));
  expect(
    menu
      .getByRole("option", { name: "All steps" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  fireEvent.click(menu.getByRole("option", { name: "Tool" }));
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(screen.queryByText("Inspect the game")).toBeNull();
  expect(
    screen.getByRole("button", { name: /Read file.*Succeeded/ }),
  ).toBeTruthy();
  expect(document.activeElement).toBe(trigger);
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("option", { name: "All steps" }));
  expect(screen.getByText("Inspect the game")).toBeTruthy();
});

it("allows keyboard category selection and closes on Escape without changing it", () => {
  setup();
  const trigger = screen.getByRole("button", { name: "Trace category" });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  expect(document.activeElement).toBe(
    screen.getByRole("option", { name: "All steps" }),
  );
  fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
  fireEvent.keyDown(document.activeElement!, { key: "Enter" });
  expect(trigger.textContent).toContain("Input");
  expect(
    screen.queryByRole("button", { name: /Read file.*Succeeded/ }),
  ).toBeNull();
  fireEvent.keyDown(trigger, { key: "ArrowUp" });
  fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(trigger.textContent).toContain("Input");
  expect(document.activeElement).toBe(trigger);
});

it("follows the actual bottom after selecting latest and appending a recorded step", () => {
  const view = setup();
  const list = screen.getByRole("list", { name: "Recorded trace" });
  let height = 400;
  Object.defineProperties(list, {
    scrollHeight: { configurable: true, get: () => height },
    clientHeight: { configurable: true, value: 100 },
  });
  fireEvent.click(screen.getByRole("button", { name: "Follow latest" }));
  expect(list.scrollTop).toBe(300);
  height = 500;
  view.update([
    ...messages,
    {
      id: "tail",
      invocation_id: "main",
      role: "assistant",
      content_blocks: [{ type: "text", text: "A new recorded step" }],
    },
  ]);
  expect(list.scrollTop).toBe(400);
});

it("pauses following after scrolling up and resumes only when latest is requested", () => {
  const view = setup();
  const list = screen.getByRole("list", { name: "Recorded trace" });
  let height = 400;
  Object.defineProperties(list, {
    scrollHeight: { configurable: true, get: () => height },
    clientHeight: { configurable: true, value: 100 },
  });
  list.scrollTop = 40;
  fireEvent.scroll(list);
  expect(
    screen
      .getByRole("button", { name: "Follow latest" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
  height = 500;
  view.update([
    ...messages,
    {
      id: "tail",
      invocation_id: "main",
      role: "assistant",
      content_blocks: [{ type: "text", text: "A new recorded step" }],
    },
  ]);
  expect(list.scrollTop).toBe(40);
  fireEvent.click(screen.getByRole("button", { name: "Follow latest" }));
  expect(list.scrollTop).toBe(400);
  expect(
    screen
      .getByRole("button", { name: "Follow latest" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});

it("keeps resizing pinned only while following and ignores a queued observer after scrolling up", () => {
  let resized = () => {};
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  setup();
  const list = screen.getByRole("list", { name: "Recorded trace" });
  let height = 400;
  Object.defineProperties(list, {
    scrollHeight: { configurable: true, get: () => height },
    clientHeight: { configurable: true, value: 100 },
  });
  fireEvent.click(screen.getByRole("button", { name: "Follow latest" }));
  height = 800;
  resized();
  expect(list.scrollTop).toBe(700);
  list.scrollTop = 50;
  fireEvent.scroll(list);
  height = 900;
  resized();
  expect(list.scrollTop).toBe(50);
});

it("keeps a manually selected page when new trace entries arrive", () => {
  const rows = Array.from({ length: 201 }, (_, index) => ({
    id: `message-${index}`,
    invocation_id: "main",
    role: "assistant",
    content_blocks: [{ type: "text", text: `Recorded response ${index}` }],
  }));
  const view = setup(rows);
  fireEvent.click(screen.getByRole("button", { name: "Previous trace page" }));
  view.update([
    ...rows,
    {
      id: "new-message",
      invocation_id: "main",
      role: "assistant",
      content_blocks: [{ type: "text", text: "New live response" }],
    },
  ]);
  expect(screen.getByText("Recorded response 100")).toBeTruthy();
  expect(screen.getByText("Recorded response 199")).toBeTruthy();
  expect(screen.queryByText("New live response")).toBeNull();
});

it("keeps tool details collapsed and exposes paired arguments and results on demand", () => {
  setup();
  expect(screen.queryByText("The hidden file result")).toBeNull();
  const toggle = screen.getByRole("button", { name: /Read file.*Succeeded/ });
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(toggle);
  expect(screen.getByText("The hidden file result")).toBeTruthy();
  expect(screen.getByText('"path": "game.js"', { exact: false })).toBeTruthy();
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  expect(screen.queryByText("Child report")).toBeNull();
});

it("searches full results and follows the selected Agent without mixing content", () => {
  const view = setup();
  fireEvent.change(screen.getByRole("searchbox", { name: "Search trace" }), {
    target: { value: "hidden file result" },
  });
  expect(
    screen.getByRole("button", { name: /Read file.*Succeeded/ }),
  ).toBeTruthy();
  view.select("child");
  expect(screen.getByText("Child report")).toBeTruthy();
  const owner = within(screen.getByLabelText("Trace owner"));
  expect(owner.getByText("tester · 1")).toBeTruthy();
  expect(owner.getByText("Subagent")).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: /Read file.*Succeeded/ }),
  ).toBeNull();
});

it("limits rendered rows while allowing navigation through all recorded history", () => {
  const rows = Array.from({ length: 230 }, (_, index) => ({
    id: `message-${index}`,
    invocation_id: "main",
    role: "assistant",
    content_blocks: [{ type: "text", text: `Recorded response ${index}` }],
  }));
  setup(rows);
  const list = screen.getByRole("list", { name: "Recorded trace" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(30);
  expect(screen.getByText("Recorded response 229")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Previous trace page" }));
  expect(within(list).getAllByRole("listitem")).toHaveLength(100);
  expect(screen.getByText("Recorded response 100")).toBeTruthy();
  expect(screen.queryByText("Recorded response 229")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Follow latest" }));
  expect(screen.getByText("Recorded response 229")).toBeTruthy();
});

it.each(["text", "reasoning"])(
  "loads oversized %s details only on expansion and in chunks",
  (type) => {
    const long = `Start ${"x".repeat(18000)} final recorded detail`;
    setup([
      {
        id: "long",
        invocation_id: "main",
        role: "assistant",
        content_blocks: [{ type, text: long }],
      },
    ]);
    expect(document.querySelector("pre")).toBeNull();
    fireEvent.click(
      within(screen.getByRole("list", { name: "Recorded trace" })).getByRole(
        "button",
        { name: type === "reasoning" ? /^Thinking/ : /^Response/ },
      ),
    );
    expect(document.querySelector("pre")?.textContent?.length).toBe(16000);
    expect(screen.queryByText(/final recorded detail/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show more detail" }));
    expect(document.querySelector("pre")?.textContent).toBe(long);
  },
);

it("loads the selected recorded thought only when expanded and keeps it out of responses", async () => {
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: {
      id: "thought-message",
      content_blocks: [
        { type: "reasoning", block_id: "earlier", text: "Earlier thought." },
        {
          type: "reasoning",
          block_id: "chosen",
          text: "Recorded reasoning detail.",
        },
      ],
    },
  });
  setup([
    {
      id: "thought-message",
      status: "completed",
      invocation_id: "main",
      content_blocks: [
        { type: "reasoning", block_id: "chosen" },
        { type: "text", text: "The public response." },
      ],
    },
  ]);
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Trace category" }));
  fireEvent.click(screen.getByRole("option", { name: "Reasoning" }));
  expect(screen.queryByText("The public response.")).toBeNull();
  const toggle = screen.getByRole("button", { name: /^Thinking/ });
  fireEvent.click(toggle);
  await waitFor(() =>
    expect(screen.getByText("Recorded reasoning detail.")).toBeTruthy(),
  );
  expect(screen.queryByText("Earlier thought.")).toBeNull();
  expect(bridge.request).toHaveBeenCalledOnce();
  expect(bridge.request).toHaveBeenCalledWith("getMessage", {
    path: { message_id: "thought-message" },
  });
  fireEvent.click(toggle);
  expect(screen.queryByText("Recorded reasoning detail.")).toBeNull();
  expect(bridge.request).toHaveBeenCalledOnce();
});
