import { randomBytes } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";
import type { CoreClient } from "../transport/http";

export interface BrowserPairing {
  readonly client: CoreClient;
  readonly key: string;
  readonly epoch: string;
}

export interface ClaimedVerification {
  owner: { session_id: string; run_id: string; generation: number; operation_id?: string };
  scenario: {
    entry_path: string;
    calls?: readonly { tool: string }[];
    entry_mode?: "preview" | "file" | "http";
    service?: { mount: string };
  };
}

interface ReportReply {
  continue: boolean;
  assertion_error?: unknown;
  artifact?: { artifact_id?: string };
}

interface ApplicationReply {
  status: number;
  content_type: string;
  location?: string;
  body: string;
}

// Retained abort reasons must not capture the native page or its download controller on the call stack.
const pageClosed = new DOMException("Browser page access has ended.", "AbortError");

function jsonBytes(value: unknown) {
  return Buffer.from(JSON.stringify(value));
}

async function browserBytes(
  pair: BrowserPairing, path: string, signal: AbortSignal, body?: Buffer, attempt?: string,
): Promise<Buffer> {
  signal.throwIfAborted();
  const response = await pair.client.open(new URL("/api/v1" + path, pair.client.endpoint), {
    method: body === undefined ? "GET" : "POST",
    signal,
    ...(attempt ? { lane: "browserClaim", totalTimeout: 5000 } : {}),
    headers: {
      ...(attempt ? { "x-zeek-browser-claim": attempt } : {}),
      "x-zeek-browser-key": pair.key,
      "x-zeek-browser-epoch": pair.epoch,
      ...(body === undefined ? {} : { "content-type": "application/json" }),
    },
    body,
  });
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of response) {
    size += chunk.length;
    if (size > 24 * 1024 * 1024) {
      response.destroy();
      throw new Error("Browser response exceeds its byte boundary.");
    }
    chunks.push(Buffer.from(chunk));
  }
  signal.throwIfAborted();
  const result = Buffer.concat(chunks, size);
  if ((response.statusCode || 500) >= 300)
    throw Object.assign(new Error("Browser control rejected: " + result.toString().slice(0, 800)), {
      status: response.statusCode,
    });
  return result;
}

function issuedPair(client: CoreClient, key: string, body: Buffer): BrowserPairing {
  const epoch: unknown = JSON.parse(body.toString())?.epoch;
  if (typeof epoch !== "string" || !/^[a-f0-9]{48}$/.test(epoch))
    throw new Error("Browser host registration did not return a valid epoch.");
  return { client, key, epoch };
}

export async function pairBrowser(
  client: CoreClient, key: string, capability: unknown, signal: AbortSignal,
): Promise<BrowserPairing> {
  const body = await browserBytes({ client, key, epoch: "" }, "/browser-hosts/register", signal, jsonBytes(capability));
  return issuedPair(client, key, body);
}

export async function reconnectBrowser(previous: BrowserPairing, signal: AbortSignal): Promise<BrowserPairing> {
  const body = await browserBytes(previous, "/browser-hosts/reconnect", signal, jsonBytes({}));
  return issuedPair(previous.client, previous.key, body);
}

// All execution requests are bound to the original pairing, execution and cancellation signal.
export function browserExecutionChannel(pair: BrowserPairing, id: string, signal: AbortSignal) {
  const base = `/browser-executions/${id}`;
  const page = new AbortController();
  const pageAccess = AbortSignal.any([signal, page.signal]);
  let sequence = 0;
  let previousReceipt = Promise.resolve();
  async function post<T>(path: string, body: Buffer, lifetime = signal): Promise<T> {
    return JSON.parse((await browserBytes(pair, path, lifetime, body)).toString()) as T;
  }
  async function sendReport(envelope: Buffer): Promise<ReportReply> {
    // Only resend the same receipt identity. A claim or a page action is never retried here.
    for (let attempt = 0; ; attempt++) {
      try {
        const result = await post<ReportReply>(base + "/reports", envelope);
        if (result?.continue !== true)
          throw Object.assign(new Error("Browser execution permission was withdrawn."), { status: 409 });
        return result;
      } catch (error) {
        const status = (error as { status?: number }).status || 0;
        if (attempt >= 2 || signal.aborted || (status >= 400 && status < 500)) throw error;
        await delay(150 * (attempt + 1), undefined, { signal });
      }
    }
  }
  return {
    async claim(): Promise<ClaimedVerification> {
      const attempt = randomBytes(16).toString("hex");
      try {
        const payload = await browserBytes(
          pair, `/browser-hosts/${pair.epoch}/claims`, signal, jsonBytes({ execution_id: id }), attempt,
        );
        const admission = JSON.parse(payload.toString());
        if (admission?.execution_id !== id || !admission.owner || !admission.scenario)
          throw new Error("The browser claim returned an invalid assignment.");
        return admission;
      } catch (error) {
        if (!signal.aborted) {
          // Report only the failed handshake. A conflicting claim or a ready page is irrevocable.
          await browserBytes(pair, base + "/claim-failure", signal, jsonBytes({}), attempt).catch(() => {});
        }
        throw error;
      }
    },
    // The page can disappear while its final checkpoint still needs the service connection.
    closePageAccess: () => page.abort(pageClosed),
    resource: (path: string) => browserBytes(pair, base + "/resources?path=" + encodeURIComponent(path), pageAccess),
    application: (request: unknown) => post<ApplicationReply>(base + "/application", jsonBytes(request), pageAccess),
    async report(kind: string, payload: unknown): Promise<ReportReply> {
      const envelope = jsonBytes({ sequence: sequence + 1, kind, payload });
      sequence++;
      // Native loss can report a failure while an earlier checkpoint is still in transit.
      const receipt = previousReceipt.then(() => sendReport(envelope));
      previousReceipt = receipt.then(() => undefined, () => undefined);
      return receipt;
    },
  };
}

export type BrowserVerificationIO = Pick<
  ReturnType<typeof browserExecutionChannel>, "resource" | "application" | "report" | "closePageAccess"
>;
