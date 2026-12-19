// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

const choicePrompt =
  "I couldn't tell which task you meant. Continue an earlier task or start a new one?";
function ambiguous() {
  return new ServiceError({
    code: "dependency_conflict",
    status: 409,
    message:
      "Choose whether this request continues a prior task or starts new work.",
    retryable: false,
    details: {
      service: {
        development_choice_required: true,
        development_ids: ["game"],
        routing_confidence: 0.1,
      },
    },
  });
}

async function setup(replies: (Error | null)[] = [], running = false) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext();
  bridge.request.mockImplementation(async (operation) => {
    if (["createTurn", "submitRunInput"].includes(operation)) {
      const error = replies.shift();
      if (error) throw error;
      return { status: 202, headers: {}, data: { run_id: "accepted" } };
    }
    return {
      status: 200,
      headers: {},
      data:
        operation === "getWorkspaceAvailability"
          ? { status: "available" }
          : operation === "listSessionDevelopments"
            ? {
                items: [
                  { id: "game", goal: "Game collision", status: "completed" },
                ],
              }
            : { items: [] },
    };
  });
  await act(async () => {
    render(
      <PreferencesProvider>
        <ClientTestContext value={client}>
          <Composer
            session={{ id: crypto.randomUUID(), workspace_id: "ws" }}
            run={
              running
                ? { id: "run", status: "running", version: 1, generation: 1 }
                : {}
            }
            onRun={vi.fn()}
          />
        </ClientTestContext>
      </PreferencesProvider>,
    );
  });
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  const attempts = () =>
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "createTurn",
    );
  const submit = (value?: string) => {
    if (value !== undefined) fireEvent.change(input, { target: { value } });
    fireEvent.keyDown(input, { key: "Enter" });
  };
  return { client, input, attempts, submit };
}

it("sends automatically without displaying or loading task choices", async () => {
  const { attempts, submit, input } = await setup();
  expect(
    screen.queryByRole("button", { name: "Task relationship" }),
  ).toBeNull();
  submit("Build a game");
  await waitFor(() => expect(input.value).toBe(""));
  expect(attempts()[0][1].body.development_action).toBe("auto");
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "listSessionDevelopments",
    ),
  ).toBe(false);
});

it.each([
  ["Continue task: Game collision", "continue", "game"],
  ["New independent task", "new", undefined],
])(
  "asks only after ambiguity and sends the explicit choice %s once",
  async (option, action, id) => {
    const { input, attempts, submit, client } = await setup([ambiguous()]);
    submit("Repair collision");
    await screen.findByText(choicePrompt);
    expect(input.value).toBe("Repair collision");
    expect(attempts()).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Send message" })).toHaveProperty(
      "disabled",
      true,
    );
    submit();
    expect(attempts()).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Task relationship" }));
    fireEvent.click(await screen.findByRole("option", { name: option }));
    expect(attempts()).toHaveLength(1);
    submit();
    await waitFor(() => expect(input.value).toBe(""));
    expect(attempts()).toHaveLength(2);
    const automatic = attempts()[0][1],
      explicit = attempts()[1][1];
    expect(automatic.body.development_action).toBe("auto");
    expect(explicit.body.development_action).toBe(action);
    expect(explicit.body.development_id).toBe(id);
    expect(explicit.body.input).toEqual(automatic.body.input);
    expect(explicit.requestId).not.toBe(automatic.requestId);
    expect(client.notice).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Task relationship" }),
    ).toBeNull();
    submit("Add touch support");
    await waitFor(() => expect(input.value).toBe(""));
    expect(attempts()[2][1].body.development_action).toBe("auto");
    expect(attempts()[2][1].body.development_id).toBeUndefined();
  },
);

it.each([
  new Error(
    "Choose whether this request continues a prior task or starts new work.",
  ),
  new ServiceError({
    code: "dependency_conflict",
    status: 409,
    message: "Finish existing work first.",
    retryable: false,
  }),
  new ServiceError({
    code: "dependency_unavailable",
    status: 503,
    message:
      "Task routing timed out. Your message has not been submitted; retry sending.",
    retryable: true,
    details: { service: { phase: "task_routing", reason: "model_timeout" } },
  }),
])(
  "does not interpret an ordinary failure as task ambiguity: %s",
  async (error) => {
    const { submit, input, client } = await setup([error]);
    submit("Keep my draft");
    await waitFor(() =>
      expect(client.notice).toHaveBeenCalledWith(error.message),
    );
    expect(input.value).toBe("Keep my draft");
    expect(
      screen.queryByRole("button", { name: "Task relationship" }),
    ).toBeNull();
    expect(screen.getByRole("button", { name: "Send message" })).toHaveProperty(
      "disabled",
      false,
    );
  },
);

it("uses automatic routing again when the ambiguous message is edited", async () => {
  const { submit, input, attempts } = await setup([ambiguous()]);
  submit("Repair collision");
  await screen.findByText(choicePrompt);
  fireEvent.click(screen.getByRole("button", { name: "Task relationship" }));
  fireEvent.click(
    await screen.findByRole("option", {
      name: "Continue task: Game collision",
    }),
  );
  fireEvent.change(input, { target: { value: "Build a separate timer" } });
  expect(screen.queryByText(choicePrompt)).toBeNull();
  submit();
  await waitFor(() => expect(input.value).toBe(""));
  expect(attempts()[1][1].body.development_action).toBe("auto");
  expect(attempts()[1][1].body.development_id).toBeUndefined();
});

it("preserves the explicit choice and request identity after an uncertain send", async () => {
  const { submit, input, attempts, client } = await setup([
    ambiguous(),
    new Error("Connection interrupted"),
  ]);
  submit("Repair collision");
  await screen.findByText(choicePrompt);
  fireEvent.click(screen.getByRole("button", { name: "Task relationship" }));
  fireEvent.click(
    await screen.findByRole("option", {
      name: "Continue task: Game collision",
    }),
  );
  submit();
  await waitFor(() =>
    expect(client.notice).toHaveBeenCalledWith("Connection interrupted"),
  );
  expect(input.value).toBe("Repair collision");
  submit();
  await waitFor(() => expect(input.value).toBe(""));
  expect(attempts()).toHaveLength(3);
  expect(attempts()[1][1]).toEqual(attempts()[2][1]);
});

it("keeps running guidance on its existing task without asking for a relationship", async () => {
  const { submit, input } = await setup([], true);
  expect(
    screen.queryByRole("button", { name: "Task relationship" }),
  ).toBeNull();
  submit("Check the keyboard controls");
  await waitFor(() => expect(input.value).toBe(""));
  const guidance = bridge.request.mock.calls.find(
    ([op]) => op === "submitRunInput",
  )!;
  expect(guidance[1].body.kind).toBe("steer");
  expect(guidance[1].body.development_action).toBeUndefined();
  expect(guidance[1].body.development_id).toBeUndefined();
});
