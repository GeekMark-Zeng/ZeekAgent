// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { request } from "../../packages/desktop-bridge/channel-client";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({
  request: vi.fn(),
  uploadFile: vi.fn(),
}));
let width = 600;
let paneHeight = 500;
const observers = new Set<ResizeObserverCallback>();
beforeEach(() => {
  width = 600;
  paneHeight = 500;
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  vi.stubGlobal("innerHeight", 800);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 1;
  });
  vi.stubGlobal("cancelAnimationFrame", vi.fn());
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private callback: ResizeObserverCallback) {
        observers.add(callback);
      }
      observe() {}
      disconnect() {
        observers.delete(this.callback);
      }
    },
  );
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("chat-pane")
        ? paneHeight
        : parseFloat(this.style.height) || 36;
    },
  );
  vi.spyOn(
    HTMLTextAreaElement.prototype,
    "clientWidth",
    "get",
  ).mockImplementation(() => width);
  vi.spyOn(
    HTMLTextAreaElement.prototype,
    "scrollHeight",
    "get",
  ).mockImplementation(function (this: HTMLTextAreaElement) {
    const rows = this.value
      .split("\n")
      .reduce(
        (sum, line) => sum + Math.max(1, Math.ceil(line.length / (width / 10))),
        0,
      );
    return 16 + rows * 20;
  });
  vi.mocked(request).mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getWorkspaceAvailability"
        ? { status: "available" }
        : operation === "createTurn"
          ? { run_id: "run" }
          : { items: [] },
  }));
});
afterEach(() => {
  cleanup();
  observers.clear();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
function setup() {
  const context = clientContext();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <section className="chat-pane">
          <Composer
            session={{
              id: crypto.randomUUID(),
              version: 1,
              workspace_id: "ws",
            }}
            run={{}}
            onRun={() => {}}
          />
        </section>
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
}

it("grows with multiline input and shrinks after deleting text", () => {
  const input = setup();
  expect(input.rows).toBe(3);
  expect(input.style.height).toBe("76px");
  fireEvent.change(input, {
    target: {
      value: "First line\nSecond line\nThird line\nFourth line\nFifth line",
    },
  });
  expect(input.style.height).toBe("116px");
  fireEvent.change(input, { target: { value: "Short" } });
  expect(input.style.height).toBe("76px");
  expect(input.style.overflowY).toBe("hidden");
});

it("caps long drafts within the conversation pane and scrolls only the input", () => {
  const input = setup();
  fireEvent.change(input, {
    target: { value: Array(40).fill("A line").join("\n") },
  });
  expect(input.style.height).toBe("200px");
  expect(input.style.overflowY).toBe("auto");
  fireEvent.change(input, { target: { value: "" } });
  expect(input.style.height).toBe("76px");
  expect(input.style.overflowY).toBe("hidden");
});

it("keeps the caret visible when a focused draft grows beyond the height limit", () => {
  const input = setup();
  input.focus();
  fireEvent.change(input, {
    target: { value: Array(40).fill("A line").join("\n") },
  });
  expect(input.selectionStart).toBe(input.value.length);
  expect(input.scrollTop).toBe(input.scrollHeight - input.clientHeight);
});

it("preserves the reading position on pane resize and edits earlier in a long draft", () => {
  const input = setup();
  input.focus();
  const value = Array(40).fill("A line").join("\n");
  fireEvent.change(input, { target: { value } });
  input.scrollTop = 120;
  paneHeight = 400;
  act(() =>
    observers.forEach((callback) => callback([], {} as ResizeObserver)),
  );
  expect(input.scrollTop).toBe(120);
  fireEvent.change(input, {
    target: {
      value: `B${value.slice(1)}`,
      selectionStart: 40,
      selectionEnd: 40,
    },
  });
  expect(input.scrollTop).toBe(120);
  expect(input.selectionStart).toBe(40);
});

it("remeasures wrapped text when the docked pane changes width or height", () => {
  const input = setup();
  fireEvent.change(input, { target: { value: "x".repeat(90) } });
  expect(input.style.height).toBe("76px");
  width = 200;
  act(() =>
    observers.forEach((callback) => callback([], {} as ResizeObserver)),
  );
  expect(input.style.height).toBe("116px");
  paneHeight = 200;
  act(() =>
    observers.forEach((callback) => callback([], {} as ResizeObserver)),
  );
  expect(input.style.height).toBe("80px");
  expect(input.style.overflowY).toBe("auto");
});

it("retains room for three lines after a successful send clears the draft", async () => {
  const input = setup();
  fireEvent.change(input, { target: { value: "First\nSecond\nThird" } });
  expect(input.style.height).toBe("76px");
  await waitFor(() =>
    expect(
      (
        screen.getByRole("button", {
          name: "Send message",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false),
  );
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(input.value).toBe(""));
  expect(input.style.height).toBe("76px");
});

it("returns from Markdown preview to the original caret, selection and scroll offset", () => {
  const input = setup();
  expect(screen.queryByRole("button", { name: "Preview Markdown" })).toBeNull();
  const value = "## Check imports\n" + "- **same id**\n".repeat(30);
  input.focus();
  fireEvent.change(input, { target: { value } });
  input.setSelectionRange(12, 17, "backward");
  input.scrollTop = 98;
  const height = input.closest(".composer-editor")?.clientHeight;
  fireEvent.keyDown(input, { key: "M", ctrlKey: true, shiftKey: true });
  const preview = screen.getByRole("region", { name: "Markdown preview" });
  expect(preview.querySelector("h2")?.textContent).toBe("Check imports");
  expect(document.activeElement).toBe(preview);
  expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
  expect(input.closest(".composer-editor")?.clientHeight).toBe(height);
  fireEvent.keyDown(preview, { key: "Escape" });
  expect(document.activeElement).toBe(input);
  expect(input.value).toBe(value);
  expect([input.selectionStart, input.selectionEnd, input.selectionDirection, input.scrollTop])
    .toEqual([12, 17, "backward", 98]);
});

it("ignores the Markdown preview shortcut while the input method owns the keystroke", () => {
  const input = setup();
  fireEvent.change(input, { target: { value: "Draft" } });
  fireEvent.keyDown(input, { key: "M", ctrlKey: true, shiftKey: true, keyCode: 229 });
  expect(screen.queryByRole("region", { name: "Markdown preview" })).toBeNull();
  expect(screen.getByRole("textbox", { name: "Message" })).toBe(input);
});
