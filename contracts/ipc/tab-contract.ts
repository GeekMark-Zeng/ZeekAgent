export type BrowserTabId = "browser" | `browser:${string}`;
export interface BrowserTabState {
  id: BrowserTabId;
  title: string;
  url: string;
  loading: boolean;
  canGoBack: boolean;
  canGoForward: boolean;
  error: string;
}
export interface BrowserTabsState {
  tabs: BrowserTabState[];
}
export interface BrowserRectangle {
  x: number;
  y: number;
  width: number;
  height: number;
}
export type BrowserTabRequest =
  | { action: "state" }
  | {
      action: "create" | "close" | "back" | "forward" | "reload" | "stop";
      id: BrowserTabId;
    }
  | { action: "navigate"; id: BrowserTabId; url: string }
  | { action: "display"; id: BrowserTabId; rectangle?: BrowserRectangle };

export function isBrowserTabId(value: unknown): value is BrowserTabId {
  return (
    typeof value === "string" &&
    (value === "browser" ||
      /^browser:[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(
        value,
      ))
  );
}

export function browserAddress(value: string): string {
  if (
    typeof value !== "string" ||
    value.length > 8192 ||
    /[\x00-\x1f\x7f]/.test(value)
  )
    throw new Error("Enter a valid HTTP or HTTPS address.");
  const input = value.trim();
  if (input === "about:blank") return input;
  if (!input) throw new Error("Enter a website address.");
  const hostPort = /^(?:[a-z\d-]+\.)+[a-z\d-]+:\d+(?:[/?#]|$)/i.test(input);
  const scheme = /^[a-z][a-z\d+.-]*:/i.test(input) && !hostPort;
  const local =
    /^(localhost|127(?:\.\d+){0,3}|\[::1\])(?::\d+)?(?:[/?#]|$)/i.test(input);
  const url = new URL(
    scheme && !local ? input : `${local ? "http" : "https"}://${input}`,
  );
  if (
    !["http:", "https:"].includes(url.protocol) ||
    !url.hostname ||
    url.username ||
    url.password
  )
    throw new Error("Only HTTP and HTTPS pages can be opened.");
  return url.href;
}

export function validateBrowserRectangle(value: unknown): BrowserRectangle {
  const rectangle = value as BrowserRectangle;
  if (
    !rectangle ||
    typeof rectangle !== "object" ||
    Array.isArray(rectangle) ||
    Object.keys(rectangle).sort().join() !== "height,width,x,y" ||
    Object.values(rectangle).some(
      (n) => !Number.isSafeInteger(n) || n < 0 || n > 20000,
    ) ||
    rectangle.width < 1 ||
    rectangle.height < 1
  )
    throw new Error("Invalid browser page rectangle.");
  return rectangle;
}

export function validateBrowserTabRequest(value: unknown): BrowserTabRequest {
  const request = value as BrowserTabRequest;
  if (!request || typeof request !== "object" || Array.isArray(request))
    throw new Error("Invalid browser tab request.");
  const fields = Object.keys(request).sort().join();
  if (request.action === "state" && fields === "action") return request;
  if (!("id" in request) || !isBrowserTabId(request.id))
    throw new Error("Invalid user browser tab identity.");
  if (request.action === "navigate" && fields === "action,id,url")
    return { ...request, url: browserAddress(request.url) };
  if (
    request.action === "display" &&
    ["action,id", "action,id,rectangle"].includes(fields)
  )
    return {
      ...request,
      rectangle:
        request.rectangle === undefined
          ? undefined
          : validateBrowserRectangle(request.rectangle),
    };
  if (
    ["create", "close", "back", "forward", "reload", "stop"].includes(
      request.action,
    ) &&
    fields === "action,id"
  )
    return request;
  throw new Error("Unsupported browser tab operation or arguments.");
}

export class BrowserNavigationPolicy {
  private origins = new Set<string>();
  private ports = new Set<string>();
  protectService(endpoint: string) {
    const url = new URL(endpoint);
    this.origins.add(url.origin);
    // A dedicated loopback port is reserved even through aliases or DNS rebinding.
    if (
      ["localhost", "[::1]"].includes(url.hostname) ||
      /^127\./.test(url.hostname)
    )
      this.ports.add(url.port || (url.protocol === "https:" ? "443" : "80"));
  }
  permits(value: string, resource = false): boolean {
    if (value === "about:blank") return true;
    try {
      const url = new URL(value);
      const protocols = resource
        ? ["http:", "https:", "ws:", "wss:", "blob:", "data:"]
        : ["http:", "https:"];
      if (!protocols.includes(url.protocol) || url.username || url.password)
        return false;
      if (url.protocol === "blob:") return this.permits(url.pathname, true);
      if (url.protocol === "data:") return resource;
      return (
        !this.origins.has(url.origin.replace(/^ws/, "http")) &&
        !this.ports.has(
          url.port ||
            (["https:", "wss:"].includes(url.protocol) ? "443" : "80"),
        ) &&
        url.hostname !== "preview.zeek.invalid"
      );
    } catch {
      return false;
    }
  }
}
