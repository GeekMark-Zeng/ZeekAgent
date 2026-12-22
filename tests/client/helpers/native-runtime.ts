import { mkdir, mkdtemp } from "node:fs/promises";
import { join, resolve } from "node:path";

export const nativeRuntime = resolve(process.env.ZEEK_TEST_NATIVE_RUNTIME || "desktop-resources/core-runtime");

export async function desktopFixture(name: string) {
  const base = resolve(".dev/studio-client/tmp");
  await mkdir(base, { recursive: true });
  return mkdtemp(join(base, name + "-"));
}
