// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceSessionGroup } from "../src/features/conversation/WorkspaceSessionGroup";
import { PreferencesProvider } from "../src/preferences";
import { TooltipLayer, TOOLTIP_DELAY_MS } from "../src/TooltipLayer";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("shows a tab title with its separate description below it", () => {
  vi.useFakeTimers();
  render(
    <PreferencesProvider>
      <div
        data-tooltip="A long page title"
        data-tooltip-description="https://example.test/a/long/path"
      >
        Page tab
      </div>
      <TooltipLayer />
    </PreferencesProvider>,
  );
  fireEvent.pointerOver(screen.getByText("Page tab"));
  act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS));
  const tooltip = screen.getByRole("tooltip");
  expect(tooltip.querySelector("strong")?.textContent).toBe(
    "A long page title",
  );
  expect(tooltip.querySelector("p")?.textContent).toBe(
    "https://example.test/a/long/path",
  );
});

it("keeps a tab tooltip available while another panel scrolls", () => {
  vi.useFakeTimers();
  render(
    <PreferencesProvider>
      <header data-testid="tab-strip">
        <div data-tooltip="Page title">Page tab</div>
      </header>
      <section aria-label="Session output">Streaming response</section>
      <TooltipLayer />
    </PreferencesProvider>,
  );
  fireEvent.pointerOver(screen.getByText("Page tab"));
  act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS / 2));
  fireEvent.scroll(screen.getByRole("region", { name: "Session output" }));
  act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS / 2));
  expect(screen.getByRole("tooltip").textContent).toBe("Page title");
  fireEvent.scroll(screen.getByRole("region", { name: "Session output" }));
  expect(screen.getByRole("tooltip").textContent).toBe("Page title");
  fireEvent.scroll(screen.getByTestId("tab-strip"));
  expect(screen.queryByRole("tooltip")).toBeNull();
});

it.each([
  "Project",
  "A workspace with a name that is far longer than the sidebar width",
])(
  "shows the full name and path for %s without mixing in the warning tooltip",
  async (workspaceName) => {
    vi.useFakeTimers();
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    const context = clientContext();
    vi.spyOn(context.api, "read").mockResolvedValue({ status: "missing" });
    await act(async () => {
      render(
        <PreferencesProvider>
          <ClientTestContext value={context}>
            <WorkspaceSessionGroup
              workspaceId="w1"
              workspace={{
                id: "w1",
                name: workspaceName,
                root_path: "C:/Projects/Moved",
              }}
            >
              <button>Open history</button>
            </WorkspaceSessionGroup>
            <TooltipLayer />
          </ClientTestContext>
        </PreferencesProvider>,
      );
    });
    const name = screen.getByText(workspaceName);
    const warning = screen.getByLabelText("Directory not found");
    fireEvent.pointerOver(name);
    act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS));
    expect(screen.getByRole("tooltip").textContent).toBe(
      `${workspaceName}\nC:/Projects/Moved`,
    );
    expect(name.closest("[title]")).toBeNull();
    fireEvent.pointerOut(name, { relatedTarget: warning });
    fireEvent.pointerOver(warning);
    act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS));
    expect(screen.getAllByRole("tooltip")).toHaveLength(1);
    expect(screen.getByRole("tooltip").textContent).toBe("Directory not found");
    expect(warning.closest("[title]")).toBeNull();
    fireEvent.pointerOut(warning);
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(screen.getByRole("button", { name: "Open history" })).toBeTruthy();
  },
);
