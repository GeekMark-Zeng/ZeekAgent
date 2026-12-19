import { text } from "../../../packages/client-core/records";

// Requirements and observations are data, including when their text looks like a Markdown link.
export function escapedLine(value: string) {
  return value.replace(/&/g, "&amp;")
    .replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/[\\`*_[\]~|#!()+]/g, "\\$&")
    .replace(/^(-+)(?=\s|$)/, "\\$1");
}

export function plain(value: unknown) {
  return escapedLine(text(value).replace(/\s+/gu, " ").trim());
}

export function quoteAnswer(body: string) {
  // Keep the workspace's tables and lists inside its quotation. Treat HTML, links and images as text.
  return body.split(/\r\n?|\n/u).map(line => "> " + line.replace(/&/g, "&amp;")
    .replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\[/g, "&#91;").replace(/\]/g, "&#93;")).join("\n");
}
