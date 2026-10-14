// @vitest-environment jsdom
import type { ReactNode } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const layout = vi.hoisted(() => ({ contextVisible: true }));

vi.mock("../src/features/docking/DockLayout", () => ({
  DockLayout: ({
    panels,
  }: {
    panels: { conversation: ReactNode; context: ReactNode };
  }) => (
    <>
      {panels.conversation}
      {layout.contextVisible && panels.context}
    </>
  ),
}));
vi.mock("../src/features/conversation/Composer", () => ({
  Composer: () => <div>Composer</div>,
}));
vi.mock("../src/state/use-run-stream", () => ({
  useRunStream: (id: string) => ({
    loaded: true,
    revision: 0,
    run: { id, status: "succeeded" },
    messages: [
      {
        id: `${id}-message`,
        role: "assistant",
        invocation_id: `${id}-main`,
        content_blocks: [{ type: "text", text: "Result" }],
      },
    ],
    invocations: [
      {
        id: `${id}-main`,
        kind: "main_agent",
        agent_ref: "builtin:build",
        status: "succeeded",
      },
      {
        id: `${id}-child`,
        kind: "subagent",
        parent_id: `${id}-main`,
        agent_ref: "builtin:tester",
        status: "succeeded",
      },
      {
        id: `${id}-pending`,
        kind: "subagent",
        parent_id: `${id}-main`,
        agent_ref: "builtin:reviewer",
        status: "running",
      },
    ],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    activeTools: [],
  }),
}));

beforeEach(() => {
  layout.contextVisible = true;
  vi.stubGlobal("innerWidth", 1440);
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function setup(tokens: number | null = 55555, kind?: string) {
  const client = clientContext({ connected: false });
  for (const id of ["r1", "r2"]) {
    client.api.set(
      "getSession",
      { path: { session_id: id === "r1" ? "s1" : "s2" } },
      { id: id === "r1" ? "s1" : "s2", active_run_id: id },
    );
    client.api.set(
      "getInvocationContext",
      { path: { invocation_id: `${id}-main` } },
      {
        invocation_id: `${id}-main`,
        estimated_input_tokens: id === "r1" ? tokens : 777,
        kind,
        model_ref: `${id}-main-model`,
      },
    );
    client.api.set(
      "getInvocationContext",
      { path: { invocation_id: `${id}-child` } },
      {
        invocation_id: `${id}-child`,
        estimated_input_tokens: 10764,
        model_ref: `${id}-child-model`,
      },
    );
    client.api.set(
      "getInvocationContext",
      { path: { invocation_id: `${id}-pending` } },
      {
        invocation_id: `${id}-pending`,
        estimated_input_tokens: 4321,
        kind: "projection",
      },
    );
  }
  const ui = () => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(ui());
  return { client, refresh: () => view.rerender(ui()) };
}
const mainCounter = () =>
  screen.getByRole("button", { name: /^Main Agent context/ });
const childCounter = () =>
  screen.getByRole("button", { name: /^Subagent context/ });
const openChild = (name = "tester") =>
  fireEvent.click(
    screen.getByRole("button", { name: `Open agent output: ${name}` }),
  );

it("keeps the footer and inspector on the visible Agent and opens the same Agent's details", async () => {
  const { client, refresh } = setup();
  expect(mainCounter().textContent).toBe("55.56K tokens");
  openChild();
  expect(screen.getByText("r1-child-model")).toBeTruthy();
  expect(childCounter().textContent).toBe("10.76K tokens");
  expect(childCounter().getAttribute("data-tooltip")).toContain("10764");
  fireEvent.click(childCounter());
  expect(client.openAction).toHaveBeenCalledWith({
    operation: "getInvocationContext",
    options: { path: { invocation_id: "r1-child" } },
  });
  layout.contextVisible = false;
  refresh();
  expect(screen.queryByText("r1-child-model")).toBeNull();
  act(() =>
    client.api.set(
      "getInvocationContext",
      { path: { invocation_id: "r1-child" } },
      { estimated_input_tokens: 1234567 },
    ),
  );
  expect(childCounter().textContent).toBe("1.23M tokens");
  act(() =>
    client.api.set(
      "getInvocationContext",
      { path: { invocation_id: "r1-main" } },
      { estimated_input_tokens: 76543, model_ref: "updated-main" },
    ),
  );
  expect(childCounter().textContent).toBe("1.23M tokens");
  fireEvent.click(screen.getByRole("tab", { name: "Conversation" }));
  expect(mainCounter().textContent).toBe("76.54K tokens");
  fireEvent.click(screen.getByRole("tab", { name: "tester" }));
  fireEvent.click(screen.getByRole("button", { name: "Close panel: tester" }));
  expect(mainCounter().textContent).toBe("76.54K tokens");
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: /^Subagent context/ }),
    ).toBeNull(),
  );
});

it("clears the previous Agent count on session and blank-conversation changes", () => {
  const { client, refresh } = setup();
  openChild();
  client.selectedSessionId = "s2";
  refresh();
  expect(mainCounter().textContent).toBe("777 tokens");
  expect(screen.queryByText("10.76K tokens")).toBeNull();
  client.selectedSessionId = "";
  refresh();
  expect(
    screen.getByRole("button", { name: /^Main Agent context/ }).textContent,
  ).toBe("— tokens");
  expect((mainCounter() as HTMLButtonElement).disabled).toBe(true);
});

it("shows an unavailable count for an uncaptured child instead of retaining another Agent's count", () => {
  setup();
  openChild("reviewer");
  expect(
    screen.getByText("This Agent has not sent a model request yet."),
  ).toBeTruthy();
  expect(childCounter().textContent).toBe("— tokens");
});

it("places task output speed beside context and follows the open Agent", () => {
  const { client } = setup();
  act(() => {
    client.api.set(
      "getRunOutputRate",
      { path: { run_id: "r1" } },
      {
        mode: "average",
        tokens_per_second: 18.25,
        estimated: false,
      },
    );
    client.api.set(
      "getRunOutputRate",
      { path: { run_id: "r1" }, query: { invocation_id: "r1-child" } },
      {
        mode: "average",
        tokens_per_second: 7.5,
        estimated: false,
      },
    );
  });
  expect(mainCounter().nextElementSibling?.textContent).toBe("18.3 tok/s");
  openChild();
  expect(childCounter().nextElementSibling?.textContent).toBe("7.5 tok/s");
});

it.each([
  [0, "0"],
  [999, "999"],
  [1000, "1.00K"],
  [12345, "12.35K"],
  [999999, "1000.00K"],
  [1000000, "1.00M"],
  [1234567, "1.23M"],
  [1000000000, "1000.00M"],
  [null, "—"],
] as const)("formats %s tokens as %s in the footer", (tokens, expected) => {
  setup(tokens);
  expect(mainCounter().textContent).toBe(`${expected} tokens`);
});
