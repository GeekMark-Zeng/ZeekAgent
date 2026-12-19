// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(kind: "commands" | "agents", name: string, description: string) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  const context = clientContext();
  bridge.request.mockImplementation(async (operation, options) => ({
    status: 200,
    headers: {},
    data:
      operation === "getCatalog" && options?.path?.kind === kind
        ? {
            items: [
              { id: `${kind}:${name}`, name, description, available: true },
            ],
          }
        : {},
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Composer
          session={{ id: crypto.randomUUID() }}
          run={{}}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return screen.getByRole("textbox") as HTMLTextAreaElement;
}

it("shows the slash command and its localized purpose without changing the inserted command", async () => {
  const input = setup(
    "commands",
    "agents",
    "Read available agent completion candidates.",
  );
  fireEvent.change(input, { target: { value: "/" } });
  const option = await screen.findByRole("option", { name: /\/agents/ });
  expect(option.textContent).toContain(
    "\u67e5\u770b\u53ef\u7528\u667a\u80fd\u4f53\u5217\u8868\u3002",
  );
  fireEvent.click(option);
  expect(input.value).toBe("/agents ");
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "executeCommand",
    ),
  ).toBe(false);
});

it("does not offer or query worker completions in a Sim draft", async () => {
  const input = setup("agents", "reviewer", "Build");
  fireEvent.change(input, { target: { value: "/sim Ask @" } });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.querySelector(".composer-help")?.textContent).not.toContain("@");
  expect(bridge.request.mock.calls.some(([operation, options]) =>
    operation === "getCatalog" && options?.path?.kind === "agents"
  )).toBe(false);
  fireEvent.change(input, { target: { value: "/standard Ask @" } });
  expect(await screen.findByRole("option", { name: /@reviewer/ })).toBeTruthy();
});

it("shows agent names and descriptions verbatim and inserts the selected mention", async () => {
  const input = setup("agents", "reviewer", "Build");
  fireEvent.change(input, { target: { value: "Ask @" } });
  const option = await screen.findByRole("option", { name: /@reviewer/ });
  expect(option.textContent).toBe("@reviewerBuild");
  fireEvent.click(option);
  await waitFor(() => expect(input.value).toBe("Ask @reviewer "));
});
