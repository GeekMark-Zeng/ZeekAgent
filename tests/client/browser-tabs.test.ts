import { expect, it } from "vitest";
import {
  browserAddress,
  BrowserNavigationPolicy,
  validateBrowserTabRequest,
} from "../../contracts/ipc/tab-contract";

it("normalizes explicit browser addresses without accepting privileged schemes or credentials", () => {
  expect(browserAddress("example.com/docs")).toBe("https://example.com/docs");
  expect(browserAddress("example.com:8443/docs")).toBe(
    "https://example.com:8443/docs",
  );
  expect(browserAddress("localhost:8080/app")).toBe(
    "http://localhost:8080/app",
  );
  for (const url of [
    "file:///C:/secret",
    "studio://app",
    "javascript:alert(1)",
    "data:text/html,hello",
    "https://user:password@example.com",
    "chrome://settings",
    "https://example.com\n",
  ]) {
    expect(() => browserAddress(url)).toThrow();
  }
});

it("admits only user tab identities and named navigation controls", () => {
  expect(
    validateBrowserTabRequest({ action: "create", id: "browser" }),
  ).toEqual({ action: "create", id: "browser" });
  for (const input of [
    { action: "navigate", id: "a".repeat(48), url: "https://example.com" },
    { action: "create", id: "browser", preload: "secret" },
    { action: "evaluate", id: "browser", script: "42" },
    {
      action: "display",
      id: "browser",
      rectangle: { x: -1, y: 0, width: 100, height: 100 },
    },
  ])
    expect(() => validateBrowserTabRequest(input)).toThrow();
});

it("denies service ports through aliases and privileged resources while allowing normal web pages", () => {
  const policy = new BrowserNavigationPolicy();
  policy.protectService("http://127.0.0.1:54821");
  for (const url of [
    "http://localhost:54821/api",
    "http://127.1:54821/api",
    "http://[::1]:54821/api",
    "http://alias.invalid:54821/api",
    "ws://127.0.0.1:54821/events",
    "studio://app/",
    "file:///C:/Windows/win.ini",
    "https://preview.zeek.invalid/",
  ])
    expect(policy.permits(url, true)).toBe(false);
  expect(policy.permits("https://example.com")).toBe(true);
  expect(policy.permits("http://127.0.0.1:3000/app")).toBe(true);
  expect(policy.permits("blob:https://example.com/worker", true)).toBe(true);
  expect(policy.permits("data:text/plain,test", true)).toBe(true);
  expect(policy.permits("data:text/html,test")).toBe(false);
});

it.each(["http://127.0.0.2:54822", "http://localhost:80"])(
  "reserves the admitted loopback service port for %s even through a hostname alias",
  (endpoint) => {
    const policy = new BrowserNavigationPolicy();
    policy.protectService(endpoint);
    const port = new URL(endpoint).port || "80";
    expect(policy.permits(`http://alias.invalid:${port}/api`, true)).toBe(
      false,
    );
  },
);
