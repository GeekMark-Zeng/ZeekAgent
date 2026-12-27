// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { FactoryReset } from "../../apps/studio/src/features/settings/FactoryReset";
import { LanguageContext } from "../../packages/design-system/i18n";

const review = vi.fn();
vi.mock("../../packages/desktop-bridge/channel-client", () => ({
  desktopBridge: () => ({ reviewFactoryReset: review }),
}));
afterEach(() => {
  cleanup();
  review.mockReset();
});

function show() {
  render(<LanguageContext.Provider value="en"><FactoryReset managed /></LanguageContext.Provider>);
  fireEvent.click(screen.getByText("Review reset"));
}
it("does not offer maintenance for external connections", () => {
  render(<FactoryReset managed={false} />);
  expect(screen.queryByRole("button")).toBeNull();
});
it("requires the exact typed word before requesting a native review", () => {
  show();
  const next = screen.getByText("Exit and review");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "reset" } });
  fireEvent.click(next);
  expect(review).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "RESET" } });
  fireEvent.click(next);
  fireEvent.click(next);
  expect(review).toHaveBeenCalledExactlyOnceWith("en");
});
it("discards the typed confirmation on cancellation", () => {
  show();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "RESET" } });
  fireEvent.click(screen.getByText("Cancel"));
  fireEvent.click(screen.getByText("Review reset"));
  expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("");
  expect(review).not.toHaveBeenCalled();
});
it("surfaces a failed handoff without claiming success", async () => {
  review.mockRejectedValueOnce(new Error("missing helper"));
  show();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "RESET" } });
  fireEvent.click(screen.getByText("Exit and review"));
  expect((await screen.findByRole("alert")).textContent).toContain("Check the built-in service");
});
