import { randomUUID } from "node:crypto";
import { open, rename, rm } from "node:fs/promises";
import { dirname, extname, join } from "node:path";
import { failure } from "../transport/errors";

export async function writeVerificationMarkdown(destination: string, markdown: string, signal: AbortSignal) {
  if (extname(destination).toLowerCase() !== ".md")
    throw failure("invalid_report_filename", "Choose a Markdown (.md) file.");
  signal.throwIfAborted();
  const temporary = join(dirname(destination), `.studio-report-${randomUUID()}.tmp`);
  const file = await open(temporary, "wx", 0o600);
  let saved = false;
  try {
    await file.writeFile(markdown, { encoding: "utf8", signal });
    await file.sync();
    await file.close();
    signal.throwIfAborted();
    await rename(temporary, destination);
    saved = true;
    return Buffer.byteLength(markdown);
  } finally {
    await file.close();
    if (!saved) await rm(temporary, { force: true });
  }
}
