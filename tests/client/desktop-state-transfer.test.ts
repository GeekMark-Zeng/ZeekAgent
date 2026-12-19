// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { captureState, importState, validateStateEntries } from "../../contracts/ipc/state-transfer";

afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); });

it("exports preferences and workflow drafts without unrelated or secret values", () => {
  localStorage.setItem("zeek-studio-theme", "light");
  localStorage.setItem("zeek-studio-workflow:w1:draft", '{"nodes":[]}');
  localStorage.setItem("provider-key", "private");
  expect(captureState(localStorage)).toEqual({
    "zeek-studio-theme": "light", "zeek-studio-workflow:w1:draft": '{"nodes":[]}',
  });
  expect(() => validateStateEntries({ "provider-key": "private" })).toThrow("unsupported");
});

it("imports only once and keeps later user changes", () => {
  importState(localStorage, { "zeek-studio-theme": "light" }, "digest");
  localStorage.setItem("zeek-studio-theme", "dark");
  importState(localStorage, { "zeek-studio-theme": "light" }, "digest");
  expect(localStorage.getItem("zeek-studio-theme")).toBe("dark");
});

it("rejects conflicting target state before writing any entry", () => {
  localStorage.setItem("zeek-studio-theme", "dark");
  expect(() => importState(localStorage, {
    "zeek-studio-appearance": "{}", "zeek-studio-theme": "light",
  }, "digest")).toThrow("conflict");
  expect(localStorage.length).toBe(1);
});

it("rolls back partially imported entries if storage becomes unavailable", () => {
  const set = Storage.prototype.setItem;
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(function(this: Storage, key, value) {
    if (key === "zeek-studio-state-import") throw new Error("Storage quota exceeded");
    set.call(this, key, value);
  });
  expect(() => importState(localStorage, { "zeek-studio-theme": "light" }, "digest")).toThrow("quota");
  expect(localStorage.length).toBe(0);
});
