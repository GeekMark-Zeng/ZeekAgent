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
import { AppearanceSettings } from "../../apps/studio/src/AppearanceSettings";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { normalizePreferences } from "../../packages/client-core/settings/preferences-model";
import { desktopAvailable } from "../../packages/desktop-bridge/channel-client";
import { listSystemFonts } from "../../packages/desktop-bridge/system-fonts";

vi.mock("../../packages/desktop-bridge/system-fonts", () => ({ listSystemFonts: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => ({ desktopAvailable: vi.fn() }));
beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  vi.mocked(desktopAvailable).mockReturnValue(true);
  vi.mocked(listSystemFonts).mockResolvedValue([
    "Aptos",
    "Cascadia Code",
    "Maple Mono",
  ]);
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const show = () =>
  render(
    <PreferencesProvider>
      <AppearanceSettings />
    </PreferencesProvider>,
  );

it("offers searchable installed families in the UI font menu and saves the selection immediately", async () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "UI font" }));
  expect(
    await screen.findByRole("option", { name: "Maple Mono" }),
  ).toBeTruthy();
  fireEvent.change(screen.getByRole("textbox", { name: "Search fonts" }), {
    target: { value: "maple" },
  });
  expect(screen.queryByRole("option", { name: "Aptos" })).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: "Maple Mono" }));
  expect(
    JSON.parse(localStorage.getItem("zeek-studio-appearance")!).uiFont,
  ).toBe("system:Maple Mono");
  expect(
    document.documentElement.style.getPropertyValue("--ui-font"),
  ).toContain('"Maple Mono"');
});

it("lets the code font use an installed family independently of the UI font", async () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Code font" }));
  fireEvent.click(await screen.findByRole("option", { name: "Cascadia Code" }));
  const saved = JSON.parse(localStorage.getItem("zeek-studio-appearance")!);
  expect(saved).toMatchObject({
    uiFont: "system",
    codeFont: "system:Cascadia Code",
  });
  expect(
    document.documentElement.style.getPropertyValue("--code-font"),
  ).toContain('"Cascadia Code"');
  expect(
    document.documentElement.style.getPropertyValue("--ui-font"),
  ).toContain("Segoe UI");
});

it("restores a saved system family before the installed list finishes loading", async () => {
  let finish!: (fonts: string[]) => void;
  vi.mocked(listSystemFonts).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({
      language: "en",
      uiFont: "system:Aptos",
      codeFont: "fira",
    }),
  );
  show();
  expect(screen.getByRole("button", { name: "UI font" }).textContent).toContain(
    "Aptos",
  );
  expect(
    document.documentElement.style.getPropertyValue("--ui-font"),
  ).toContain('"Aptos"');
  await act(async () => finish(["Aptos"]));
  expect(
    JSON.parse(localStorage.getItem("zeek-studio-appearance")!).uiFont,
  ).toBe("system:Aptos");
});

it("preserves a missing saved font while explaining fallback in the menu", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en", codeFont: "system:Removed Font" }),
  );
  show();
  await waitFor(() => expect(listSystemFonts).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("button", { name: "Code font" }));
  expect(
    await screen.findByText("Not installed; using a fallback font."),
  ).toBeTruthy();
  expect(
    screen
      .getByRole("option", { name: "Removed Font" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  expect(
    JSON.parse(localStorage.getItem("zeek-studio-appearance")!).codeFont,
  ).toBe("system:Removed Font");
});

it("keeps presets usable after enumeration failure and can retry", async () => {
  vi.mocked(listSystemFonts).mockRejectedValueOnce(
    new Error("Font enumeration failed"),
  );
  show();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry font discovery" }),
  );
  await waitFor(() => expect(listSystemFonts).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByRole("button", { name: "Code font" }));
  expect(
    await screen.findByRole("option", { name: "Cascadia Code" }),
  ).toBeTruthy();
  expect(screen.getByRole("option", { name: "JetBrains Mono" })).toBeTruthy();
});

it("uses presets without requesting native fonts in a browser preview", () => {
  vi.mocked(desktopAvailable).mockReturnValue(false);
  show();
  expect(listSystemFonts).not.toHaveBeenCalled();
  expect(
    screen.getByText("Open the desktop app to browse installed fonts."),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Code font" }));
  fireEvent.click(screen.getByRole("option", { name: "Fira Code" }));
  expect(
    JSON.parse(localStorage.getItem("zeek-studio-appearance")!).codeFont,
  ).toBe("fira");
});

it("uses the shared selection menu for interface language", () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Interface language" }));
  fireEvent.click(screen.getByRole("option", { name: "Simplified Chinese" }));
  expect(
    JSON.parse(localStorage.getItem("zeek-studio-appearance")!).language,
  ).toBe("zh-CN");
});

it("quotes installed font families instead of interpreting them as a CSS font list", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en", uiFont: 'system:Example, "Quoted" Font' }),
  );
  show();
  expect(document.documentElement.style.getPropertyValue("--ui-font")).toMatch(
    /^"Example, \\"Quoted\\" Font",/,
  );
});

it("rejects malformed saved system font identifiers while preserving legacy presets", () => {
  expect(
    normalizePreferences({
      uiFont: "system:\nInvalid",
      codeFont: "fira",
    } as never),
  ).toEqual({
    language: "zh-CN",
    uiFont: "system",
    codeFont: "fira",
    uiFontSize: 14,
    darkPalette: "studio",
    lightPalette: "studio",
  });
});

it("adjusts and restores the UI text size in whole pixels without changing font families", () => {
  const view = show();
  const slider = screen.getByRole("slider", { name: "UI text size" });
  expect(slider.getAttribute("step")).toBe("1");
  fireEvent.change(slider, { target: { value: "17" } });
  expect(
    document.documentElement.style.getPropertyValue("--ui-font-size"),
  ).toBe("17px");
  expect(
    JSON.parse(localStorage.getItem("zeek-studio-appearance")!),
  ).toMatchObject({
    uiFontSize: 17,
    uiFont: "system",
    codeFont: "jetbrains",
  });
  view.unmount();
  show();
  expect(
    (screen.getByRole("slider", { name: "UI text size" }) as HTMLInputElement)
      .value,
  ).toBe("17");
  fireEvent.click(screen.getByRole("button", { name: "Reset text size" }));
  expect(
    document.documentElement.style.getPropertyValue("--ui-font-size"),
  ).toBe("14px");
});

it("rounds a previously saved fractional text size before displaying and persisting it", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en", uiFontSize: 17.65 }),
  );
  show();
  expect(
    (screen.getByRole("slider", { name: "UI text size" }) as HTMLInputElement)
      .value,
  ).toBe("18");
  expect(
    document.documentElement.style.getPropertyValue("--ui-font-size"),
  ).toBe("18px");
  expect(
    JSON.parse(localStorage.getItem("zeek-studio-appearance")!).uiFontSize,
  ).toBe(18);
});

it("normalizes invalid saved text sizes and clamps finite values to the accessible range", () => {
  expect(
    normalizePreferences({ uiFontSize: Number.NaN } as never),
  ).toHaveProperty("uiFontSize", 14);
  expect(normalizePreferences({ uiFontSize: 5 } as never)).toHaveProperty(
    "uiFontSize",
    12,
  );
  expect(normalizePreferences({ uiFontSize: 40 } as never)).toHaveProperty(
    "uiFontSize",
    24,
  );
});

it.each([
  ["UI font", 432],
  ["Code font", 432],
  ["Interface language", 432],
  ["Code language", 160],
])("matches the %s menu to its field width", (label, width) => {
  show();
  const trigger = screen.getByRole("button", { name: String(label) });
  vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(
    new DOMRect(80, 500, Number(width), 34),
  );
  fireEvent.click(trigger);
  const panel = screen.getByRole("listbox", {
    name: String(label),
  }).parentElement!;
  expect(panel.style.width).toBe(`${width}px`);
  expect(panel.style.left).toBe("80px");
});

it("remeasures the font menu after resizing and keeps it within the viewport", () => {
  show();
  const trigger = screen.getByRole("button", { name: "Code font" });
  const bounds = vi
    .spyOn(trigger, "getBoundingClientRect")
    .mockReturnValue(new DOMRect(0, 500, window.innerWidth + 100, 34));
  fireEvent.click(trigger);
  let panel = screen.getByRole("listbox", { name: "Code font" }).parentElement!;
  expect(panel.style.width).toBe(`${window.innerWidth - 16}px`);
  expect(panel.style.left).toBe("8px");
  fireEvent(window, new Event("resize"));
  expect(screen.queryByRole("listbox")).toBeNull();
  bounds.mockReturnValue(new DOMRect(80, 500, 280, 34));
  fireEvent.click(trigger);
  panel = screen.getByRole("listbox", { name: "Code font" }).parentElement!;
  expect(panel.style.width).toBe("280px");
  expect(panel.style.left).toBe("80px");
});
