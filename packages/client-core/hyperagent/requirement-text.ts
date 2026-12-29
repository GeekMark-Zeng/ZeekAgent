export function shortenQuotedPath(quoted: string, path: string) {
  if (path.length <= 60) return quoted;
  const parts = path.split(/[\\/]+/).filter(Boolean);
  if (parts.length <= 2) return quoted;
  return quoted[0] + "…/" + parts.slice(-2).join("/") + quoted.slice(1 + path.length);
}

export function compactRequirement(value: string) {
  return value.replace(/(["'])([A-Za-z]:[\\/][^"'\n]+|\\\\[^"'\n]+|\/[^"'\n]+)(?:\1|$)/g,
    (quoted, _quote, path: string) => shortenQuotedPath(quoted, path));
}

// A chat without a planning summary uses the first message with its line breaks flattened.
// Keep the original label available to tooltips and destructive confirmations.
export function conversationHeading(value: string) {
  const heading = /^ {0,3}#{1,6}[ \t]+([^\r\n]+)/u.exec(value)?.[1];
  if (!heading) return value;
  const table = /\|\s*:?-{3,}:?\s*\|/u.test(heading) ? heading.indexOf("|") : -1;
  const title = (table > 0 ? heading.slice(0, table) : heading)
    .split(/\s+(?:`{3,}|~{3,})/u, 1)[0]
    .trim()
    .replace(/\s+#+$/u, "")
    .replace(/(\*\*|__|`)(.+?)\1/gu, "$2");
  return title || value;
}
