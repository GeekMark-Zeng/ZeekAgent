import type { MenuRequest } from "../../../contracts/ipc/menus";
import { failure } from "../transport/errors";
import { validateIdentity } from "../transport/contract";

export function validateMenuRequest(value: unknown): MenuRequest {
  const invalid = () => failure("invalid_ipc", "Invalid menu surface request.");
  if (!value || typeof value !== "object" || Array.isArray(value))
    throw invalid();
  const row = value as Record<string, unknown>;
  if (typeof row.popupId !== "string") throw invalid();
  validateIdentity(row.popupId);
  if (!["configure", "show", "close"].includes(String(row.action)))
    throw invalid();
  const keys =
    row.action === "configure"
      ? [
          "action",
          "popupId",
          "sourceId",
          "anchor",
          "size",
          "closeOnBlur",
          "focusable",
        ]
      : ["action", "popupId"];
  if (Object.keys(row).some((key) => !keys.includes(key))) throw invalid();
  if (row.action === "configure") {
    if (row.sourceId !== null) {
      if (typeof row.sourceId !== "string") throw invalid();
      validateIdentity(row.sourceId);
    }
    if (
      typeof row.closeOnBlur !== "boolean" ||
      typeof row.focusable !== "boolean"
    )
      throw invalid();
    const dimensions = (input: unknown, names: string[]) => {
      if (!input || typeof input !== "object" || Array.isArray(input))
        throw invalid();
      const dimensions = input as Record<string, unknown>;
      if (
        Object.keys(dimensions).length !== names.length ||
        Object.keys(dimensions).some((key) => !names.includes(key))
      )
        throw invalid();
      for (const name of names) {
        const number = dimensions[name];
        if (
          typeof number !== "number" ||
          !Number.isFinite(number) ||
          Math.abs(number) > 100_000 ||
          (["width", "height"].includes(name) && (number <= 0 || number > 8192))
        )
          throw invalid();
      }
    };
    dimensions(row.anchor, ["x", "y", "width", "height"]);
    dimensions(row.size, ["width", "height"]);
  }
  return row as unknown as MenuRequest;
}
