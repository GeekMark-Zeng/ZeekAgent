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

it("shows one app tooltip for the hovered workspace name or warning without a native path tooltip", async () => {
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
              name: "Project",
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
  const name = screen.getByText("Project");
  const warning = screen.getByLabelText("Directory not found");
  fireEvent.pointerOver(name);
  act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS));
  expect(screen.getByRole("tooltip").textContent).toBe("C:/Projects/Moved");
  fireEvent.pointerOut(name, { relatedTarget: warning });
  fireEvent.pointerOver(warning);
  act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS));
  expect(screen.getAllByRole("tooltip")).toHaveLength(1);
  expect(screen.getByRole("tooltip").textContent).toBe("Directory not found");
  expect(warning.closest("[title]")).toBeNull();
  fireEvent.pointerOut(warning);
  expect(screen.queryByRole("tooltip")).toBeNull();
  expect(screen.getByRole("button", { name: "Open history" })).toBeTruthy();
});
