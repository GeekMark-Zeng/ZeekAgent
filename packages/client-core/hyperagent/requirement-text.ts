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
