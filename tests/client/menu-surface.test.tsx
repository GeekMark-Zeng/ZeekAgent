// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MenuSelect } from "../../apps/studio/src/features/shared/MenuSelect";
import type { DesktopBridge } from "../../contracts/ipc/bridge";
import type { DesktopMenus, MenuConfiguration } from "../../contracts/ipc/menus";
const { JSDOM } = await vi.importActual<{
  JSDOM: new (
    html: string,
    options: { url: string; pretendToBeVisual: boolean },
  ) => { window: Window };
}>("jsdom");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
function setup() {
  const popup = new JSDOM(
    '<!doctype html><html data-menu-window><body><div id="menu-root"></div></body></html>',
    { url: "http://localhost:1420/menu-shell.html", pretendToBeVisual: true },
  );
  const closed = new Set<(id: string) => void>();
  const menus: DesktopMenus = {
    configure: vi.fn(async (request: MenuConfiguration) => ({
      popupId: request.popupId,
      frameName: `zeek-menu-${request.popupId}`,
      url: popup.window.location.href,
      ...request.size,
    })),
    show: vi.fn(async () => {}),
    close: vi.fn(async () => {}),
    onClosed(callback) {
      closed.add(callback);
      return () => {
        closed.delete(callback);
      };
    },
  };
  vi.stubGlobal("zeekDesktop", { menus } as DesktopBridge);
  vi.spyOn(window, "open").mockReturnValue(popup.window as unknown as Window);
  Object.defineProperty(popup.window.document, "readyState", {
    value: "complete",
  });
  return { popup, menus, closed, content: within(popup.window.document.body) };
}
it("renders the same interactive options in the owned window and commits a selection once", async () => {
  const { menus, content } = setup();
  const change = vi.fn();
  render(
    <MenuSelect
      label="Choice"
      icon="settings"
      value="first"
      options={[
        { value: "first", label: "First" },
        { value: "second", label: "Second" },
      ]}
      onChange={change}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Choice" }));
  await waitFor(() => expect(content.getByRole("listbox")).toBeTruthy());
  await waitFor(() => expect(menus.show).toHaveBeenCalledOnce());
  expect(screen.queryByRole("listbox")).toBeNull();
  fireEvent.keyDown(content.getByRole("option", { name: "First" }), {
    key: "ArrowDown",
  });
  expect(content.getByRole("option", { name: "Second" })).toBe(
    content.getByRole("listbox").ownerDocument.activeElement,
  );
  fireEvent.keyDown(content.getByRole("option", { name: "Second" }), {
    key: "Enter",
  });
  expect(change).toHaveBeenCalledExactlyOnceWith("second");
  expect(content.queryByRole("listbox")).toBeNull();
  expect(menus.close).toHaveBeenCalledOnce();
});
it("applies the pending size when menu content changes without changing its height", async () => {
  const { menus, content } = setup();
  const choice = (label: string) => (
    <MenuSelect
      label="Choice"
      icon="settings"
      value="first"
      options={[{ value: "first", label }]}
      onChange={vi.fn()}
    />
  );
  const view = render(choice("Initial"));
  fireEvent.click(screen.getByRole("button", { name: "Choice" }));
  await waitFor(() => expect(menus.show).toHaveBeenCalledOnce());
  const popup = content.getByRole("listbox").parentElement!;
  vi.spyOn(popup, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 260, 148));
  let finish!: () => void;
  vi.mocked(menus.configure).mockImplementationOnce(request => new Promise(resolve => {
    finish = () => resolve({
      popupId: request.popupId,
      frameName: "adjusted",
      url: popup.ownerDocument.location.href,
      ...request.size,
    });
  }));
  view.rerender(choice("Updated"));
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  view.rerender(choice("Updated again"));
  await act(async () => {
    await new Promise(requestAnimationFrame);
    finish();
  });
  expect(content.getByRole("option", { name: "Updated again" })).toBeTruthy();
  expect(popup.style.maxHeight).toBe("148px");
});

it("reuses an already loaded stylesheet when its original build asset is no longer available", async () => {
  const { content, popup } = setup();
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = "http://localhost:1420/assets/replaced-build.css";
  const sheet = new CSSStyleSheet();
  sheet.insertRule(".menu-select-popover { border-radius: 10px; }");
  Object.defineProperty(link, "sheet", { value: sheet });
  document.head.append(link);
  try {
    render(
      <MenuSelect
        label="Choice"
        icon="settings"
        value="first"
        options={[{ value: "first", label: "First" }]}
        onChange={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Choice" }));
    await waitFor(() => expect(content.getByRole("listbox")).toBeTruthy());
    expect(popup.window.document.head.textContent).toContain(
      "border-radius: 10px",
    );
    expect(
      popup.window.document.querySelector('link[href*="replaced-build"]'),
    ).toBeNull();
  } finally {
    link.remove();
  }
});
it("retains the search field and parent-owned callbacks across a filter update", async () => {
  const { content } = setup();
  render(
    <MenuSelect
      label="Choice"
      searchLabel="Find a choice"
      icon="settings"
      value="first"
      options={[
        { value: "first", label: "First" },
        { value: "second", label: "Second" },
      ]}
      onChange={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Choice" }));
  const search = await waitFor(() =>
    content.getByRole("textbox", { name: "Find a choice" }),
  );
  fireEvent.change(search, { target: { value: "Second" } });
  expect(content.getAllByRole("option")).toHaveLength(1);
  expect(content.getByRole("textbox")).toBe(search);
  fireEvent.keyDown(search, { key: "Escape" });
  expect(screen.getByRole("button", { name: "Choice" })).toBe(
    document.activeElement,
  );
});
it("disposes an asynchronously prepared menu when its trigger closes before window creation", async () => {
  const { menus } = setup();
  let resolve!: (info: Awaited<ReturnType<DesktopMenus["configure"]>>) => void;
  vi.mocked(menus.configure).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  render(
    <MenuSelect
      label="Choice"
      icon="settings"
      value=""
      options={[]}
      onChange={vi.fn()}
    />,
  );
  const trigger = screen.getByRole("button", { name: "Choice" });
  fireEvent.click(trigger);
  fireEvent.click(trigger);
  const request = vi.mocked(menus.configure).mock.calls[0][0];
  resolve({
    popupId: request.popupId,
    url: "http://localhost:1420/menu-shell.html",
    frameName: "closed",
    width: 260,
    height: 100,
  });
  await waitFor(() =>
    expect(menus.close).toHaveBeenCalledWith(request.popupId),
  );
  expect(window.open).not.toHaveBeenCalled();
  expect(screen.queryByRole("listbox")).toBeNull();
});

it("keeps an open desktop menu in sync with the selected palette", async () => {
  const { popup, content } = setup();
  const root = document.documentElement;
  try {
    root.dataset.palette = "iris";
    render(<MenuSelect label="Choice" icon="settings" value="first"
      options={[{ value: "first", label: "First" }]} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Choice" }));
    await content.findByRole("listbox");
    expect(popup.window.document.documentElement.dataset.palette).toBe("iris");
    root.dataset.palette = "mocha";
    await waitFor(() => expect(popup.window.document.documentElement.dataset.palette).toBe("mocha"));
  } finally {
    delete root.dataset.palette;
  }
});
