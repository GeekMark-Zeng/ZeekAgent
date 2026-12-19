import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import {
  maximumStateBytes,
  stateTransferVersion,
  validateStateEntries,
} from "../../../contracts/ipc/state-transfer";
import { failure } from "../transport/errors";

export async function readTransferredState(path: string) {
  let bytes: Buffer;
  try {
    bytes = await readFile(path);
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return undefined;
    throw error;
  }
  if (bytes.length > maximumStateBytes * 2)
    throw failure(
      "state_transfer_invalid",
      "Desktop state export exceeds its limit.",
    );
  const document = JSON.parse(bytes.toString("utf8"));
  if (
    document.version !== stateTransferVersion ||
    typeof document.payload !== "string" ||
    createHash("sha256").update(document.payload).digest("hex") !==
      document.sha256
  )
    throw failure(
      "state_transfer_invalid",
      "Desktop state export failed integrity validation. Existing preferences were preserved.",
    );
  return {
    entries: validateStateEntries(JSON.parse(document.payload)),
    identity: document.sha256 as string,
  };
}
