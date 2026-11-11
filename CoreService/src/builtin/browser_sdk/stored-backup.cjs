// Keep only a digest in the scenario owner; the original ledger never enters a tool message.
exports.savedJson = async (page, observations, key, action) => {
  if (typeof key !== "string" || !key.length || key.length > 160)
    throw new Error("Use one observed local storage key.");
  const faults = (observations.savedJsonFaults ||= new Map());
  if (action === "corrupt" && (faults.has(key) || faults.size >= 8))
    throw new Error(
      "An owned storage fault must not be replaced in the same scenario.",
    );
  if (action !== "corrupt" && !faults.has(key))
    throw new Error("No original saved JSON belongs to this scenario and key.");
  const digest = await page.evaluate(
    async ({ key, action }) => {
      const raw = localStorage.getItem(key);
      if (action === "protected") {
        if (raw !== "{")
          throw new Error(
            "The original unreadable storage marker was overwritten.",
          );
        return null;
      }
      if (
        raw === null ||
        raw.length > 524288 ||
        new TextEncoder().encode(raw).length > 524288
      )
        throw new Error(
          "Select an existing saved JSON record no larger than 512 KiB.",
        );
      function canonical(value, depth) {
        if (depth > 64)
          throw new Error("The saved JSON is too deeply nested for a fixture.");
        if (Array.isArray(value))
          return value.map((item) => canonical(item, depth + 1));
        if (value !== null && typeof value === "object")
          return Object.fromEntries(
            Object.keys(value)
              .sort()
              .map((k) => [k, canonical(value[k], depth + 1)]),
          );
        return value;
      }
      const bytes = new TextEncoder().encode(
        JSON.stringify(canonical(JSON.parse(raw), 0)),
      );
      const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
      if (localStorage.getItem(key) !== raw)
        throw new Error("Saved data changed during observation.");
      if (action === "corrupt") localStorage.setItem(key, "{");
      return Array.from(hash, (b) => b.toString(16).padStart(2, "0")).join("");
    },
    { key, action },
  );
  if (action === "corrupt") faults.set(key, digest);
  if (action === "restored" && faults.get(key) !== digest)
    throw new Error(
      "The restored ledger does not match the original saved JSON data.",
    );
  return { key, state: action, original_sha256: faults.get(key) };
};
