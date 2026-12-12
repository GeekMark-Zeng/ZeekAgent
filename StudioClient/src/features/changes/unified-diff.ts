export interface DiffLine {
  content: string;
  kind: "context" | "normal" | "added" | "removed";
  number: number | null;
  oldNumber?: number;
}
export function unifiedDiffLines(source: string): DiffLine[] {
  let oldLine = 0,
    newLine = 0,
    oldRemaining = 0,
    newRemaining = 0;
  return source.split(/\r?\n/).map((content) => {
    const hunk = content.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/);
    if (hunk) {
      oldLine = Number(hunk[1]);
      newLine = Number(hunk[3]);
      oldRemaining = hunk[2] === undefined ? 1 : Number(hunk[2]);
      newRemaining = hunk[4] === undefined ? 1 : Number(hunk[4]);
    } else if (oldRemaining || newRemaining) {
      if (content.startsWith("+")) {
        newRemaining--;
        return { content, kind: "added", number: newLine++ };
      }
      if (content.startsWith("-")) {
        oldRemaining--;
        return { content, kind: "removed", number: oldLine++ };
      }
      if (content.startsWith(" ")) {
        oldRemaining--;
        newRemaining--;
        return { content, kind: "normal", number: newLine++, oldNumber: oldLine++ };
      }
    }
    return { content, kind: "context", number: null };
  });
}
