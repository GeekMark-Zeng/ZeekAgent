// Bounded previews point to complete run logs; byte overflow is an explicit failure.
const { appendFileSync, writeFileSync } = require("node:fs");
const { join } = require("node:path");

exports.readViewport = async function readViewport(page) {
  return page.evaluate(() => {
    const root = document.compatMode === "BackCompat" && document.body
      ? document.body
      : document.documentElement;
    const scroller = document.scrollingElement || root;
    return {
      viewport_width: innerWidth,
      viewport_height: innerHeight,
      document_client_width: root.clientWidth,
      document_client_height: root.clientHeight,
      document_scroll_width: scroller.scrollWidth,
      document_scroll_height: scroller.scrollHeight,
      horizontal_overflow: scroller.scrollWidth > root.clientWidth,
    };
  });
};

exports.readDocumentFocus = async function readDocumentFocus(page) {
  try {
    return await page.evaluate(() => {
      const element = document.activeElement;
      if (!element) return null;
      return {
        tag: element.tagName.toLowerCase().slice(0, 40),
        id: element.id.slice(0, 160),
        role: (element.getAttribute("role") || "").slice(0, 80),
        type: (element.getAttribute("type") || "").slice(0, 40),
        content_editable: element.isContentEditable === true,
      };
    });
  } catch {
    return null;
  }
};

exports.observe = function observe(page, output) {
  const result = {
    console: [],
    network: [],
    counts: { console: 0, network: 0 },
    complete: { console: true, network: true },
    error: "",
  };
  const bytes = { console: 0, network: 0 };
  const names = {
    console: "console-messages.jsonl",
    network: "network-requests.jsonl",
  };
  for (const name of Object.values(names))
    writeFileSync(join(output, name), "");
  function record(kind, value) {
    const line = JSON.stringify(value) + "\n";
    result.counts[kind]++;
    if (bytes[kind] + Buffer.byteLength(line) > 16 * 1024 * 1024) {
      result.error = `Browser ${kind} evidence exceeded its 16 MiB artifact boundary; the log is incomplete.`;
      result.complete[kind] = false;
      return;
    }
    appendFileSync(join(output, names[kind]), line);
    bytes[kind] += Buffer.byteLength(line);
    if (result[kind].length >= 200) {
      result.complete[kind] = false;
      return;
    }
    const preview = Object.fromEntries(
      Object.entries(value).map(([key, item]) => {
        if (typeof item === "string" && item.length > 2000) {
          result.complete[kind] = false;
          return [key, item.slice(0, 2000)];
        }
        return [key, item];
      }),
    );
    result[kind].push(preview);
  }
  page.on("console", (message) =>
    record("console", { type: message.type(), text: message.text() }),
  );
  page.on("pageerror", (error) =>
    record("console", { type: "error", text: error.message }),
  );
  page.on("response", (response) =>
    record("network", { url: response.url(), status: response.status() }),
  );
  page.on("requestfailed", (request) =>
    record("network", {
      url: request.url(),
      error: request.failure()?.errorText,
    }),
  );
  return result;
};
