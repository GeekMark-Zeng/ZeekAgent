import { number, text, type RecordValue } from "../records";

/** Input identities are durable; a terminal application cannot become pending again. */
export function mergeRunInputs(...collections: RecordValue[][]) {
  const merged = new Map<string, RecordValue>();
  for (const rows of collections) {
    for (const row of rows) {
      const id = text(row.id);
      if (!id) continue;
      const previous = merged.get(id);
      if (previous && number(previous.version) > number(row.version)) continue;
      merged.set(id, {
        ...previous,
        ...row,
        status:
          row.status === "pending" &&
          ["applied", "rejected", "superseded"].includes(text(previous?.status))
            ? previous?.status
            : row.status,
      });
    }
  }
  return [...merged.values()];
}
