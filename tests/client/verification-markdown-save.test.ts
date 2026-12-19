import { mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";
import { writeVerificationMarkdown } from "../../apps/desktop/ipc/verification-markdown";
import { validateCall } from "../../apps/desktop/ipc/validation";

it("only accepts report text and a revision from the Studio renderer", () => {
  const call = { version: 1, id: crypto.randomUUID(), method: "verificationMarkdown",
    args: { markdown: "# Acceptance report\n", revision: 2 } };
  expect(validateCall(call).args).toEqual(call.args);
  expect(() => validateCall({ ...call, args: { ...call.args, destination: "other.md" } })).toThrow();
  expect(() => validateCall({ ...call, args: { ...call.args, revision: -1 } })).toThrow();
});

it("saves the preview bytes to the chosen Markdown file and preserves it on cancellation", async () => {
  const folder = await mkdtemp(join(tmpdir(), "studio-acceptance-"));
  try {
    const file = join(folder, "release.md");
    await writeFile(file, "old");
    const value = "# Acceptance report\n\nCrème · passed\n";
    await writeVerificationMarkdown(file, value, new AbortController().signal);
    expect(await readFile(file, "utf8")).toBe(value);
    await expect(writeVerificationMarkdown(file, "new", AbortSignal.abort())).rejects.toThrow();
    await expect(writeVerificationMarkdown(join(folder, "release.js"), value, new AbortController().signal))
      .rejects.toThrow();
    expect(await readFile(file, "utf8")).toBe(value);
    expect(await readdir(folder)).toEqual(["release.md"]);
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
});
