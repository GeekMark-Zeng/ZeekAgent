// @vitest-environment jsdom
import type { ReactNode } from "react";
import { selectSessionAgent } from "./session-agent-helpers";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../../apps/studio/src/App";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const layout = vi.hoisted(() => ({ contextVisible: true }));

vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({
    panels,
    sessionHeader,
  }: {
    panels: { conversation: ReactNode; context: ReactNode };
    sessionHeader: ReactNode;
  }) => (
    <>
      <header>{sessionHeader}</header>
      {panels.conversation}
      {layout.contextVisible && panels.context}
    </>
  ),
}));
vi.mock("../../apps/studio/src/features/conversation/Composer", () => ({
  Composer: ({ status }: { status?: ReactNode }) => <div>Composer{status}</div>,
}));
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({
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
      "getSessionContextWindow",
      { path: { session_id: id === "r1" ? "s1" : "s2" } },
      {
        invocation_id: `${id}-main`,
        estimated_input_tokens: id === "r1" ? tokens : 777,
        status: kind === "projection" ? "unavailable" : "ready",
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
  screen.getByRole("button", { name: /^Session context window/ });
const childCounter = () =>
  screen.getByRole("button", { name: /^Session context window/ });
const openChild = (name = "tester") => selectSessionAgent(name);

it("shows conversation metrics once in their composer group", () => {
  setup();
  const metrics = screen.getByRole("group", { name: "Session metrics" });
  expect(
    within(metrics).getByRole("button", {
      name: /^Session context window/,
    }).textContent,
  ).toBe("55.56K tokens");
  expect(
    screen.getAllByRole("button", {
      name: /^Session context window/,
    }),
  ).toHaveLength(1);
});

it("keeps the conversation window stable across main and child output tabs", () => {
  const { client, refresh } = setup();
  expect(mainCounter().textContent).toBe("55.56K tokens");
  openChild();
  expect(screen.getByText("r1-main-model")).toBeTruthy();
  expect(mainCounter().textContent).toBe("55.56K tokens");
  fireEvent.click(mainCounter());
  expect(client.openAction).toHaveBeenCalledWith({
    operation: "getSessionContextWindow",
    options: { path: { session_id: "s1" } },
  });
  layout.contextVisible = false;
  refresh();
  act(() =>
    client.api.set(
      "getSessionContextWindow",
      { path: { session_id: "s1" } },
      {
        status: "ready",
        estimated_input_tokens: 76543,
      },
    ),
  );
  expect(mainCounter().textContent).toBe("76.54K tokens");
});

it("clears previous counts when switching sessions or creating a blank conversation", () => {
  const { client, refresh } = setup();
  openChild();
  client.selectedSessionId = "s2";
  refresh();
  expect(mainCounter().textContent).toBe("777 tokens");
  client.selectedSessionId = "";
  refresh();
  expect(mainCounter().textContent).toBe("— tokens");
  expect((mainCounter() as HTMLButtonElement).disabled).toBe(true);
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
] as const)(
  "formats %s tokens as %s beside the composer",
  (tokens, expected) => {
    setup(tokens);
    expect(mainCounter().textContent).toBe(`${expected} tokens`);
  },
);
