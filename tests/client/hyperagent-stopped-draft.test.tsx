// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ObjectiveConversation } from "../../apps/studio/src/features/hyperagent/ObjectiveConversation";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("keeps an IME candidate in the coordination draft until the user sends the committed text", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const submissions: string[] = [];
  bridge.request.mockImplementation(async (operation, args) => {
    if (operation === "createHyperObjective") submissions.push(args.body.text);
    return { status: 200, headers: {}, data: operation === "createHyperObjective"
      ? { objective_id: "port", input_id: "note", input_revision: 1 } : { items: [] } };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ObjectiveConversation id="" epoch="ime" scope="local" detail={{}} canSend
      select={vi.fn()} clearFocus={vi.fn()} />
  </ClientTestContext></PreferencesProvider>);
  const editor = screen.getByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor, { target: { value: "ni" } });
  expect(fireEvent.keyDown(editor, { key: "Enter", isComposing: true })).toBe(true);
  expect(fireEvent.keyDown(editor, { key: "Enter", keyCode: 229 })).toBe(true);
  expect(submissions).toEqual([]);
  fireEvent.change(editor, { target: { value: "\u4f60\u597d" } });
  fireEvent.keyDown(editor, { key: "Enter" });
  await waitFor(() => expect(submissions).toEqual(["\u4f60\u597d"]));
});

it("keeps the text usable and reports when local draft storage is full", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [] } });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ObjectiveConversation id="" epoch="quota" scope="local" detail={{}} canSend coordinationEnabled={false}
      select={vi.fn()} clearFocus={vi.fn()} />
  </ClientTestContext></PreferencesProvider>);
  const input = screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  const storage = vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => {
    throw new DOMException("Storage is full", "QuotaExceededError");
  });
  try {
    fireEvent.change(input, { target: { value: "Review the report" } });
    expect(screen.getByText("This draft is only saved in this window.")).toBeTruthy();
    expect(input.value).toBe("Review the report");
    fireEvent.change(input, { target: { value: "Review the report today" } });
    expect(screen.queryByText("This draft is only saved in this window.")).toBeNull();
    expect((screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement).disabled).toBe(true);
  } finally {
    storage.mockRestore();
  }
});

it("keeps an interrupted draft available to copy without sending or changing the stopped objective", async () => {
  const content = "Recheck the packing totals.\n  Keep the original indentation.";
  const copy = vi.fn().mockResolvedValue(undefined);
  const clipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: copy } });
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [] } });
  const client = clientContext();
  const view = (intent: string) => <PreferencesProvider><ClientTestContext value={client}>
    <ObjectiveConversation id="packing" epoch="stopped-draft" scope="local"
      detail={{ intent }} canSend={intent === "active"} select={vi.fn()} clearFocus={vi.fn()} />
  </ClientTestContext></PreferencesProvider>;
  try {
    const screenView = render(view("active"));
    fireEvent.change(screen.getByRole("textbox", { name: "Message HyperAgent" }), { target: { value: content } });
    fireEvent.click(screen.getByRole("button", { name: "Designate a file to deliver" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Relative file path" }), { target: { value: "manifest.md" } });
    screenView.rerender(view("stopped"));
    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
    fireEvent.click(screen.getByText("Local draft"));
    const draft = screen.getByRole("textbox", { name: "Local draft" }) as HTMLTextAreaElement;
    expect(draft.readOnly).toBe(true);
    expect(draft.value).toBe(content);
    expect(screen.getByRole("list", { name: "Files to deliver" }).textContent).toContain("manifest.md");
    fireEvent.click(screen.getByRole("button", { name: "Copy draft" }));
    await waitFor(() => expect(copy).toHaveBeenCalledWith(content));
    expect(bridge.request.mock.calls.some(([op]) => op === "submitHyperObjectiveInput")).toBe(false);
  } finally {
    if (clipboard) Object.defineProperty(navigator, "clipboard", clipboard);
    else Reflect.deleteProperty(navigator, "clipboard");
  }
});

it("reopens a saved workspace-choice draft only in its own objective and database", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  function store(goal: string, epoch: string, content: string) {
    const base = JSON.stringify(["zeek-hyper-draft", "local", epoch, goal]);
    const recipient = { id: "choice", version: 2, action: "answer", outcome: "Check Packing" };
    localStorage.setItem(JSON.stringify([base, recipient.id, recipient.version, recipient.action]),
      JSON.stringify({ text: content, key: "", recipient }));
  }
  store("ship", "current", "The blue Packing workspace.");
  store("ship", "previous", "Different database.");
  store("shipping", "current", "Different objective.");
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [] } });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ObjectiveConversation id="ship" epoch="current" scope="local" detail={{ intent: "stopped" }}
      canSend={false} select={vi.fn()} clearFocus={vi.fn()} />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByText("Local draft"));
  expect(screen.getAllByRole("textbox").map(input => (input as HTMLTextAreaElement).value))
    .toEqual(["The blue Packing workspace."]);
  expect(screen.getByText("Check Packing")).toBeTruthy();
  expect(screen.getAllByText("Local draft")).toHaveLength(1);
});
