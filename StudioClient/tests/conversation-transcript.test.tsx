// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { ConversationTranscript } from "../src/features/conversation/ConversationTranscript";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../src/state/records";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const invocations = [
  {
    id: "main",
    kind: "main_agent",
    parent_id: null,
    status: "running",
    agent_ref: "builtin:build",
    run_id: "r1",
  },
  {
    id: "child",
    kind: "subagent",
    parent_id: "main",
    status: "running",
    agent_ref: "builtin:tester",
    run_id: "r1",
  },
];
const messages = [
  {
    id: "user",
    role: "user",
    content_blocks: [{ type: "text", text: "Test my code" }],
  },
  {
    id: "parent-output",
    role: "assistant",
    invocation_id: "main",
    content_blocks: [{ type: "text", text: "I will check the project" }],
  },
  {
    id: "child-output",
    role: "assistant",
    invocation_id: "child",
    content_blocks: [{ type: "text", text: "Private tester output" }],
  },
];
function setup(
  rows: RecordValue[] = invocations,
  tasks: RecordValue[] = [],
  run: RecordValue = { id: "r1", status: "running" },
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  bridge.request.mockImplementation(async (operation, options) => ({
    status: 200,
    headers: {},
    data:
      operation === "getInvocation"
        ? invocations.find((item) => item.id === options.path.invocation_id)
        : {},
  }));
  const component = (next: RecordValue[]) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          messages={messages}
          invocations={next}
          tasks={tasks}
          run={run}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(component(rows));
  return {
    ...view,
    update: (next: RecordValue[]) => view.rerender(component(next)),
  };
}

it.each([
  ["passed", "Check passed", "agent-finished"],
  ["blocked", "Check blocked", "agent-warning"],
  ["failed", "Check failed", "agent-warning"],
  ["skipped", "Check skipped", "agent-idle"],
  [undefined, "Check unverified", "agent-warning"],
])(
  "shows the quality outcome of a submitted %s verification report",
  (status, label, indicator) => {
    setup(
      invocations.map((item) =>
        item.id === "child" ? { ...item, status: "succeeded" } : item,
      ),
      [
        {
          id: "verification-task",
          invocation_id: "child",
          status: "succeeded",
          managed_by: "verification",
          contract: { purpose: "verification" },
          result: { structured_result: status ? { status } : undefined },
        },
      ],
      {
        id: "r1",
        status: "running",
        phases: [
          {
            details: {
              reports: {
                acceptance: { invocation_id: "child", report: { status } },
              },
            },
          },
        ],
      },
    );
    const chip = screen.getByRole("button", {
      name: "Open agent output: tester",
    });
    expect(chip.querySelector(`.${indicator}`)).not.toBeNull();
    expect(chip.querySelector(".agent-spinner")).toBeNull();
    fireEvent.click(chip);
    expect(screen.getByText(label)).toBeTruthy();
  },
);

it("keeps a passed coordinator verification awaiting explicit acceptance", () => {
  setup(
    invocations.map((item) =>
      item.id === "child" ? { ...item, status: "succeeded" } : item,
    ),
    [
      {
        id: "pending",
        invocation_id: "child",
        status: "succeeded",
        contract: { purpose: "verification" },
        result: { structured_result: { status: "passed" } },
      },
    ],
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Open agent output: tester" }),
  );
  expect(screen.getByText("Awaiting acceptance")).toBeTruthy();
});

it("keeps an active verification running even when an older report was passed", () => {
  setup(invocations, [
    {
      id: "active",
      invocation_id: "child",
      status: "running",
      managed_by: "verification",
      contract: { purpose: "verification" },
      result: { structured_result: { status: "passed" } },
    },
  ]);
  const chip = screen.getByRole("button", {
    name: "Open agent output: tester",
  });
  expect(chip.querySelector(".agent-spinner")).not.toBeNull();
  fireEvent.click(chip);
  expect(screen.getByText("Running")).toBeTruthy();
});

it("shows the service rejection instead of the model's passing report", () => {
  setup(
    invocations.map((item) =>
      item.id === "child" ? { ...item, status: "succeeded" } : item,
    ),
    [
      {
        id: "rejected",
        invocation_id: "child",
        status: "succeeded",
        managed_by: "verification",
        contract: { purpose: "verification" },
        result: { structured_result: { status: "passed" } },
      },
    ],
    {
      id: "r1",
      status: "waiting_input",
      phases: [
        {
          details: {
            reports: {
              acceptance: {
                invocation_id: "child",
                report: { status: "blocked" },
              },
            },
          },
        },
      ],
    },
  );
  const chip = screen.getByRole("button", {
    name: "Open agent output: tester",
  });
  expect(chip.querySelector(".agent-warning")).not.toBeNull();
  fireEvent.click(chip);
  expect(screen.getByText("Check blocked")).toBeTruthy();
});

it("does not mark a model report passed before the pipeline has collected it", () => {
  setup(
    invocations.map((item) =>
      item.id === "child" ? { ...item, status: "succeeded" } : item,
    ),
    [
      {
        id: "uncollected",
        invocation_id: "child",
        status: "succeeded",
        managed_by: "verification",
        contract: { purpose: "verification" },
        result: { structured_result: { status: "passed" } },
      },
    ],
  );
  const chip = screen.getByRole("button", {
    name: "Open agent output: tester",
  });
  expect(chip.querySelector(".agent-finished")).toBeNull();
  fireEvent.click(chip);
  expect(screen.getByText("Check submitted")).toBeTruthy();
});

it.each([
  ["other-agent", false, "Check submitted", "agent-idle"],
  ["child", true, "Check unverified", "agent-warning"],
])(
  "does not reuse an unrelated or stale pipeline verdict (%s, %s)",
  (owner, stale, label, indicator) => {
    setup(
      invocations.map((item) =>
        item.id === "child" ? { ...item, status: "succeeded" } : item,
      ),
      [
        {
          id: "guarded",
          invocation_id: "child",
          status: "succeeded",
          managed_by: "verification",
          contract: { purpose: "verification" },
          result: { structured_result: { status: "passed" } },
        },
      ],
      {
        id: "r1",
        status: "running",
        phases: [
          {
            details: {
              reports: {
                acceptance: {
                  invocation_id: owner,
                  stale,
                  report: { status: "passed" },
                },
              },
            },
          },
        ],
      },
    );
    const chip = screen.getByRole("button", {
      name: "Open agent output: tester",
    });
    expect(chip.querySelector(`.${indicator}`)).not.toBeNull();
    fireEvent.click(chip);
    expect(screen.getByText(label)).toBeTruthy();
  },
);

it("places open agent tabs in the supplied top header without a duplicate conversation row", () => {
  const header = document.createElement("div");
  header.setAttribute("aria-label", "Top conversation tabs");
  document.body.append(header);
  const context = clientContext();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const { container, unmount } = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          messages={messages}
          invocations={invocations}
          run={{ id: "r1", status: "running" }}
          tabsTarget={header}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Open agent output: tester" }),
  );
  expect(header.querySelector('[role="tab"]')?.textContent).toContain("tester");
  expect(
    container.querySelector('[aria-label="Conversation tabs"]'),
  ).toBeNull();
  expect(screen.getByText("Private tester output")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Close panel: tester" }));
  expect(screen.getByText("I will check the project")).toBeTruthy();
  unmount();
  header.remove();
});

it("keeps child messages out of the main conversation and opens a streaming agent tab", () => {
  const view = setup();
  expect(screen.getByText("I will check the project")).toBeTruthy();
  expect(screen.queryByText("Private tester output")).toBeNull();
  const chip = screen.getByRole("button", {
    name: "Open agent output: tester",
  });
  expect(chip.textContent).toBe("tester");
  expect(chip.querySelector(".agent-spinner")).not.toBeNull();
  fireEvent.click(chip);
  expect(
    screen.getByRole("tab", { name: "tester" }).getAttribute("aria-selected"),
  ).toBe("true");
  expect(screen.getByText("Private tester output")).toBeTruthy();
  expect(screen.queryByText("I will check the project")).toBeNull();
  view.update(
    invocations.map((item) =>
      item.id === "child" ? { ...item, status: "succeeded", version: 2 } : item,
    ),
  );
  expect(screen.getByText("Finished")).toBeTruthy();
  expect(
    screen.getByRole("tab", { name: "tester" }).querySelector(".agent-spinner"),
  ).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "Conversation" }));
  expect(
    screen.getByRole("button", { name: "Open agent output: tester" })
      .textContent,
  ).toBe("tester");
});

it("does not add clock timestamps or a second streaming label to agent actions", () => {
  const context = clientContext();
  const { container } = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          run={{ status: "running" }}
          invocations={[]}
          messages={[
            {
              id: "action",
              role: "assistant",
              status: "streaming",
              created_at: "2026-10-10T12:24:00Z",
              content_blocks: [{ type: "text", text: "Checking the project" }],
            },
          ]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(container.querySelector("time")).toBeNull();
  expect(screen.queryByText("Streaming")).toBeNull();
});

it("resolves historical invocation ownership before showing agent messages", async () => {
  setup([]);
  expect(screen.queryByText("Private tester output")).toBeNull();
  await waitFor(() =>
    expect(screen.getByText("I will check the project")).toBeTruthy(),
  );
  expect(screen.queryByText("Private tester output")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Open agent output: tester" }),
  );
  expect(screen.getByText("Private tester output")).toBeTruthy();
});
