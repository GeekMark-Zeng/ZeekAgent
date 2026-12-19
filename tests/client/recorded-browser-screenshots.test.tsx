// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { VerificationPreview } from "../../apps/studio/src/features/browser/VerificationPreview";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), downloadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  delete window.zeekDesktop;
  vi.unstubAllGlobals();
  vi.resetAllMocks();
  localStorage.clear();
});

it.each(["original", "several captures", "unavailable", "wrong owner", "missing image"])(
  "uses the %s report when a newer screenshot exists in that session", async mode => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL() { return "blob:original"; }
    static revokeObjectURL() {}
  });
  window.zeekDesktop = { browser: {
    state: async () => ({ executions: [], screenshots: [{ session_id: "s1", run_id: "newer", artifact_id: "latest" }] }),
    onChanged: () => () => {},
  } } as never;
  const capture = { step: 6, artifact_id: "original", digest: "original-digest", filename: "record.png",
    media_type: "image/png" };
  const second = { ...capture, step: 8, artifact_id: "second", filename: "second.png", digest: "second-digest" };
  let imageMissing = mode === "missing image";
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listProcessBrowserScreenshots") {
      expect(options).toEqual({ path: { process_id: "saved" }, query: {
        run_id: "old", session_id: "s1", generation: 2, report_id: "receipt",
      } });
      if (mode === "unavailable") throw new Error("Browser verification report not found.");
      return { status: 200, data: { items: mode === "several captures" ? [capture, second] : [capture] } };
    }
    if (op === "getArtifact") {
      const item = options.path.artifact_id === "second" ? second : capture;
      return { status: 200, data: {
        ...item, id: options.path.artifact_id, status: "ready",
        origin: { session_id: mode === "wrong owner" ? "another-session" : "s1", purpose: "evidence" },
      } };
    }
    if (imageMissing) throw new Error("Image data unavailable.");
    return { status: 200, body_base64: "cG5n" };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <VerificationPreview sessionId="s1" report={{
      kind: "browser_report", id: "saved", runId: "old", generation: 2, reportId: "receipt",
    }} />
  </ClientTestContext></PreferencesProvider>);
  if (mode === "original") {
    expect((await screen.findByRole("img", { name: "record.png" })).getAttribute("src")).toBe("blob:original");
    expect(screen.getByText("Step 6")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Actual size", pressed: false }));
    expect(screen.getByRole("button", { name: "Actual size", pressed: true })).toBeTruthy();
    expect(screen.getByRole("region", { name: "Screenshot contents" }).tabIndex).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "Actual size" }));
    expect(bridge.request.mock.calls.filter(([op]) => op === "getArtifactContent")).toHaveLength(1);
  } else if (mode === "several captures") {
    await screen.findByRole("img", { name: "record.png" });
    expect(bridge.request.mock.calls.some(([, opts]) => opts.path?.artifact_id === "second")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Recorded screenshots" }));
    fireEvent.click(await screen.findByRole("option", { name: /second.png/ }));
    await screen.findByRole("img", { name: "second.png" });
    expect(bridge.request.mock.calls.filter(([op]) => op === "getArtifactContent").map(([, opts]) =>
      opts.path.artifact_id)).toEqual(["original", "second"]);
  } else if (mode === "missing image") {
    expect((await screen.findByRole("alert")).textContent).toContain("Image data unavailable.");
    imageMissing = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect((await screen.findByRole("img", { name: "record.png" })).getAttribute("src")).toBe("blob:original");
  } else {
    const failure = mode === "unavailable" ? "Browser verification report not found." :
      "The recorded browser evidence is unavailable.";
    expect((await screen.findByRole("alert")).textContent).toContain(failure);
    expect(bridge.request.mock.calls.some(([op]) => op === "getArtifactContent")).toBe(false);
  }
  expect(bridge.request.mock.calls.some(([, opts]) => opts.path?.artifact_id === "latest")).toBe(false);
});
