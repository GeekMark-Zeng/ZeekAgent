import { createHash, randomUUID } from "node:crypto";
import { open, rename, rm } from "node:fs/promises";
import { basename, dirname, join } from "node:path";
import { lookup } from "mime-types";
import type { ServiceResponse } from "../../src/bridge/protocol";
import { CoreClient } from "./http";
import { cancelled, failure, networkError } from "./errors";
import type { EventSink } from "./sse";
import { prepareRequest, validateIdentity } from "./contract";

export async function upload(
  client: CoreClient,
  input: {
    id: string;
    path: string;
    purpose: string;
    sessionId?: string | null;
  },
  signal: AbortSignal,
  sink: EventSink,
): Promise<ServiceResponse> {
  validateIdentity(input.id);
  if (!["message", "import", "evidence"].includes(input.purpose))
    throw failure("invalid_purpose", "Invalid artifact purpose.");
  signal.throwIfAborted();
  const file = await open(input.path, "r");
  try {
    const metadata = await file.stat();
    if (!metadata.isFile())
      throw failure("invalid_file", "Select a regular file.");
    const boundary = `studio-${randomUUID()}`;
    const filename = basename(input.path).replace(/[\r\n"]/g, "_");
    const prefix = Buffer.from(
      `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${filename}"\r\nContent-Type: ${lookup(filename) || "application/octet-stream"}\r\n\r\n`,
    );
    const text = (name: string, value: string) =>
      `\r\n--${boundary}\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}`;
    const suffix = Buffer.from(
      text("purpose", input.purpose) +
        (input.sessionId ? text("session_id", input.sessionId) : "") +
        `\r\n--${boundary}--\r\n`,
    );
    async function* body() {
      yield prefix;
      let bytes = 0;
      for await (const chunk of file.createReadStream({
        autoClose: false,
        signal,
      })) {
        bytes += chunk.length;
        yield chunk;
        if (
          !(await sink({
            type: "transfer_progress",
            request_id: input.id,
            bytes,
            total: metadata.size,
          }))
        )
          throw cancelled();
      }
      if (bytes !== metadata.size)
        throw failure(
          "file_changed",
          "The selected file changed during upload.",
        );
      yield suffix;
    }
    const response = await client.open(
      new URL("/api/v1/artifacts", client.endpoint),
      {
        method: "POST",
        signal,
        lane: "transfer",
        body: body(),
        headers: {
          "idempotency-key": input.id,
          "content-type": `multipart/form-data; boundary=${boundary}`,
          "content-length": String(
            prefix.length + metadata.size + suffix.length,
          ),
        },
      },
    );
    return await client.decode(response);
  } catch (error) {
    throw networkError(error, signal.aborted);
  } finally {
    await file.close();
  }
}

export async function download(
  client: CoreClient,
  input: { id: string; artifactId: string; destination: string },
  signal: AbortSignal,
  sink: EventSink,
) {
  const request = {
    request_id: input.id,
    operation: "getArtifact" as const,
    path: { artifact_id: input.artifactId },
    query: {},
    headers: {},
  };
  const metadata = (await client.request(request, signal)).data as Record<
    string,
    unknown
  >;
  if (metadata?.status !== "ready")
    throw failure(
      "artifact_not_ready",
      "This artifact is not ready for download.",
    );
  if (
    typeof metadata.digest !== "string" ||
    !/^sha256:[a-f0-9]{64}$/.test(metadata.digest) ||
    !Number.isSafeInteger(metadata.byte_length) ||
    (metadata.byte_length as number) < 0
  )
    throw failure(
      "invalid_artifact",
      "Artifact metadata has no valid length or digest.",
    );
  const length = metadata.byte_length as number;
  const temporary = join(
    dirname(input.destination),
    `.studio-download-${randomUUID()}.tmp`,
  );
  const output = await open(temporary, "wx", 0o600);
  let committed = false;
  try {
    const { url } = prepareRequest(client.endpoint, {
      ...request,
      operation: "getArtifactContent",
    });
    const response = await client.open(url, { signal, lane: "transfer" });
    try {
      if (
        !response.statusCode ||
        response.statusCode < 200 ||
        response.statusCode >= 300
      )
        await client.decode(response);
      const hasher = createHash("sha256");
      let bytes = 0;
      for await (const chunk of response) {
        signal.throwIfAborted();
        bytes += chunk.length;
        if (bytes > length)
          throw failure(
            "artifact_integrity",
            "Download exceeds the declared artifact length.",
          );
        hasher.update(chunk);
        await output.writeFile(chunk);
        if (
          !(await sink({
            type: "transfer_progress",
            request_id: input.id,
            bytes,
            total: length,
          }))
        )
          throw cancelled();
      }
      if (
        bytes !== length ||
        `sha256:${hasher.digest("hex")}` !== metadata.digest
      )
        throw failure(
          "artifact_integrity",
          "Artifact length or digest verification failed. Destination was not changed.",
        );
      await output.sync();
      await output.close();
      signal.throwIfAborted();
      // Node uses the operating system's atomic replacement. Never unlink the target first.
      await rename(temporary, input.destination);
      committed = true;
      return bytes;
    } finally {
      response.destroy();
    }
  } catch (error) {
    throw networkError(error, signal.aborted);
  } finally {
    await output.close().catch(() => {});
    if (!committed) await rm(temporary, { force: true });
  }
}
