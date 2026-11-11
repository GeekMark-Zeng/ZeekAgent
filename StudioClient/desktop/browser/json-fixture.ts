/** Make a negative test input in memory; the retained download is never modified. */
const maxBytes = 512 * 1024;
const reserved = new Set(["__proto__", "constructor", "prototype"]);

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function scalar(value: unknown): boolean {
  return (
    value === null ||
    typeof value === "boolean" ||
    (typeof value === "string" && value.length <= 1024) ||
    (typeof value === "number" && Number.isFinite(value))
  );
}

function field(value: unknown, part: unknown): string | number {
  if (
    Array.isArray(value) &&
    typeof part === "number" &&
    Number.isSafeInteger(part) &&
    part >= 0 &&
    part <= 65535 &&
    Object.hasOwn(value, part)
  )
    return part;
  if (
    record(value) &&
    typeof part === "string" &&
    part.length > 0 &&
    part.length <= 96 &&
    !reserved.has(part) &&
    Object.hasOwn(value, part)
  )
    return part;
  throw new Error(
    "A JSON fixture can select only an existing field or array index.",
  );
}

export function deriveJsonFixture(
  original: Buffer,
  media: string,
  suggested: string,
  fixture: unknown,
) {
  const mime = media.split(";", 1)[0].trim().toLowerCase();
  if (
    original.length > maxBytes ||
    !(
      mime === "application/json" ||
      mime.endsWith("+json") ||
      suggested.toLowerCase().endsWith(".json")
    )
  ) {
    throw new Error(
      "JSON fixtures require a captured JSON backup of at most 512 KiB.",
    );
  }
  const data: unknown = JSON.parse(
    new TextDecoder("utf-8", { fatal: true }).decode(original),
  );
  if (!record(fixture)) throw new Error("Invalid JSON fixture description.");
  if (fixture.kind === "invalid_json" && Object.keys(fixture).length === 1)
    return { buffer: Buffer.from("{"), kind: "invalid_json", path: [] };
  if (
    fixture.kind !== "replace" ||
    Object.keys(fixture).length !== 3 ||
    !scalar(fixture.value) ||
    !Array.isArray(fixture.path) ||
    !fixture.path.length ||
    fixture.path.length > 12
  ) {
    throw new Error(
      "A replacement needs a bounded existing JSON path and one scalar value.",
    );
  }
  let parent: unknown = data;
  const path: (string | number)[] = [];
  for (const [index, part] of fixture.path.entries()) {
    const key = field(parent, part);
    path.push(key);
    const object = parent as Record<string | number, unknown>;
    if (index < fixture.path.length - 1) {
      parent = object[key];
      continue;
    }
    if (
      (object[key] !== null && typeof object[key] === "object") ||
      object[key] === fixture.value
    )
      throw new Error("A replacement must change one existing scalar field.");
    object[key] = fixture.value;
  }
  const buffer = Buffer.from(JSON.stringify(data));
  if (buffer.length > maxBytes)
    throw new Error("Derived JSON fixture exceeds 512 KiB.");
  return { buffer, kind: "replace", path };
}
