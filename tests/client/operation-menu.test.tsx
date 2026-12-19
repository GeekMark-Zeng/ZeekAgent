// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { OperationMenu } from "../../apps/studio/src/features/shared/OperationMenu";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

it("omits the retired execution details panel from run actions", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <OperationMenu
          ids={["listAttempts", "previewResume"]}
          scope={{ run_id: "run" }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "More actions" }));
  expect(screen.queryByRole("menuitem", { name: /attempts/i })).toBeNull();
  expect(screen.getByRole("menuitem", { name: /resume/i })).toBeTruthy();
});

function mount(versioned = false) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const read = vi.spyOn(context.api, "read").mockResolvedValue({
    id: "provider1",
    version: 7,
    enabled: true,
  });
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <div data-testid="clipped-parent" style={{ overflow: "hidden" }}>
          <OperationMenu
            groups={versioned ? undefined : ["Changes"]}
            ids={versioned ? ["patchProvider"] : undefined}
            scope={
              versioned ? { provider_id: "provider1" } : { copy_id: "copy1" }
            }
          />
        </div>
        <button>Outside</button>
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const trigger = screen.getByRole("button", { name: "More actions" });
  fireEvent.click(trigger);
  return { ...view, context, read, trigger };
}

it("dismisses the operation menu on outside pointer input without starting an action", () => {
  const { context, read } = mount();
  fireEvent.pointerDown(screen.getByRole("button", { name: "Outside" }));
  expect(screen.queryByRole("menu")).toBeNull();
  expect(context.openAction).not.toHaveBeenCalled();
  expect(read).not.toHaveBeenCalled();
});

it("escapes clipped panels and restores trigger focus on Escape", () => {
  const { trigger } = mount();
  const menu = screen.getByRole("menu");
  expect(screen.getByTestId("clipped-parent").contains(menu)).toBe(false);
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(screen.queryByRole("menu")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("supports keyboard navigation and opens the scoped action once", async () => {
  const { context } = mount();
  expect(document.activeElement).toBe(
    screen.getByRole("menuitem", { name: "Working directory" }),
  );
  fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
  expect(document.activeElement).toBe(
    screen.getByRole("menuitem", { name: "List Change Sets" }),
  );
  fireEvent.keyDown(document.activeElement!, { key: "Enter" });
  await waitFor(() => expect(context.openAction).toHaveBeenCalledTimes(1));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "listChangeSets",
      options: expect.objectContaining({ path: { copy_id: "copy1" } }),
    }),
  );
  expect(screen.queryByRole("menu")).toBeNull();
});

it("keeps the latest version read and scoped fields when launching a versioned action", async () => {
  const { context, read } = mount(true);
  fireEvent.click(screen.getByRole("menuitem", { name: "Patch Provider" }));
  await waitFor(() => expect(context.openAction).toHaveBeenCalledTimes(1));
  expect(read).toHaveBeenCalledWith(
    "getProvider",
    { path: { provider_id: "provider1" } },
    true,
  );
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "patchProvider",
      options: expect.objectContaining({
        path: { provider_id: "provider1" },
        headers: { "If-Match": '"7"' },
      }),
    }),
  );
});

it("places a distinct leading icon on every change action", () => {
  mount();
  const entries = screen.getAllByRole("menuitem");
  const signatures = entries.map((entry) => {
    const leading = entry.firstElementChild!;
    expect(leading.querySelector("svg")).toBeTruthy();
    return leading.getAttribute("data-menu-icon");
  });
  expect(signatures.every(Boolean)).toBe(true);
  expect(new Set(signatures).size).toBe(entries.length);
});
