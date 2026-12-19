import http, { type IncomingMessage } from "node:http";
import https from "node:https";
import { once } from "node:events";
import { lookup, type LookupOptions } from "node:dns";
import type { LookupFunction } from "node:net";
import type {
  ServiceRequest,
  ServiceResponse,
} from "../../../packages/client-sdk/protocol";
import { prepareRequest, validateEndpoint } from "./contract";
import { failure, networkError } from "./errors";
import { requestLane, transportCapacity, type TransportLane } from "./capacity";

export const maximumResponseBytes = 32 * 1024 * 1024;
export type RequestBody = Buffer | AsyncIterable<Uint8Array>;
type SocketLane = TransportLane | "browserClaim";
export class CoreClient {
  readonly endpoint: URL;
  private readonly pools = new Map<SocketLane, http.Agent>();
  private closed = false;
  constructor(endpoint: string) {
    this.endpoint = validateEndpoint(endpoint);
  }

  private pool(lane: SocketLane) {
    if (this.closed)
      throw failure("connection_closed", "This service connection is closed.");
    let agent = this.pools.get(lane);
    if (!agent) {
      const Agent =
        this.endpoint.protocol === "https:" ? https.Agent : http.Agent;
      // Claims are single-use and cannot safely be replayed on a stale keep-alive socket.
      const capacity = transportCapacity[lane === "browserClaim" ? "control" : lane].active;
      agent = new Agent({
        keepAlive: lane !== "browserClaim",
        // One internal browser-host event stream does not consume a renderer subscription slot.
        maxSockets: capacity + (lane === "stream" ? 1 : 0),
        maxTotalSockets: capacity + (lane === "stream" ? 1 : 0),
        maxFreeSockets: capacity,
        scheduling: "lifo",
      });
      this.pools.set(lane, agent);
    }
    return agent;
  }

  close() {
    this.closed = true;
    for (const agent of this.pools.values()) agent.destroy();
    this.pools.clear();
  }

  async open(
    url: URL,
    options: {
      method?: string;
      headers?: Record<string, string>;
      body?: RequestBody;
      signal: AbortSignal;
      totalTimeout?: number;
      readTimeout?: number;
      lane?: SocketLane;
    },
  ): Promise<IncomingMessage> {
    if (url.origin !== this.endpoint.origin)
      throw failure(
        "invalid_endpoint",
        "Request target does not belong to this connection.",
      );
    const { signal } = options;
    try {
      return await new Promise<IncomingMessage>((resolve, reject) => {
        let connectTimer: NodeJS.Timeout | undefined;
        let totalTimer: NodeJS.Timeout | undefined;
        const timeout = () =>
          request.destroy(
            Object.assign(new Error("Request timed out"), {
              code: "ETIMEDOUT",
            }),
          );
        const request = (url.protocol === "https:" ? https : http).request(
          url,
          {
            method: options.method || "GET",
            signal,
            agent: this.pool(options.lane ?? "normal"),
            headers: {
              "user-agent": "ZeekAgent-Studio/0.1.0",
              ...options.headers,
            },
            ...(url.hostname === "localhost"
              ? {
                  lookup: ((_host, options, callback) =>
                    lookup(
                      "127.0.0.1",
                      options as LookupOptions,
                      callback,
                    )) as LookupFunction,
                }
              : {}),
          },
        );
        if (options.totalTimeout)
          totalTimer = setTimeout(timeout, options.totalTimeout);
        request.on("socket", (socket) => {
          // A reused connection has already connected; do not start a new connect deadline.
          if (socket.connecting) {
            connectTimer = setTimeout(timeout, 5000);
            socket.once(
              url.protocol === "https:" ? "secureConnect" : "connect",
              () => clearTimeout(connectTimer),
            );
          }
        });
        request.setTimeout(options.readTimeout ?? 60000, timeout);
        const clearTimers = () => {
          clearTimeout(connectTimer);
          clearTimeout(totalTimer);
        };
        request.once("error", (error) => {
          clearTimers();
          reject(networkError(error, signal.aborted));
        });
        request.once("response", (response) => {
          clearTimeout(connectTimer);
          response.once("close", clearTimers);
          resolve(response);
        });
        if (!options.body || Buffer.isBuffer(options.body)) {
          request.end(options.body);
          return;
        }
        const source = options.body;
        const stopWriting = new AbortController();
        const stop = () => stopWriting.abort();
        const earlyResponse = () => {
          // Mark it before the response ends: an incomplete body cannot share a keep-alive socket.
          request.shouldKeepAlive = false;
          stop();
        };
        request.once("response", earlyResponse);
        request.once("close", stop);
        void (async () => {
          try {
            for await (const chunk of source) {
              if (stopWriting.signal.aborted) break;
              signal.throwIfAborted();
              if (!request.write(chunk))
                await once(request, "drain", { signal: stopWriting.signal });
            }
          } catch (error) {
            if (!stopWriting.signal.aborted)
              request.destroy(error instanceof Error ? error : new Error("Request stopped"));
          } finally {
            request.removeListener("response", earlyResponse);
            request.removeListener("close", stop);
            if (!request.destroyed) request.end();
          }
        })();
      });
    } catch (error) {
      throw networkError(error, signal.aborted);
    }
  }

  async request(
    input: ServiceRequest,
    signal: AbortSignal,
  ): Promise<ServiceResponse> {
    const { url, spec, headers } = prepareRequest(this.endpoint, input);
    if (
      input.operation === "streamEvents" ||
      spec.content_type === "multipart/form-data"
    )
      throw failure(
        "specialized_transport",
        "Use the stream or file-transfer command for this operation.",
      );
    const body =
      input.body === undefined
        ? undefined
        : Buffer.from(JSON.stringify(input.body));
    if (body) {
      headers["content-type"] = "application/json";
      headers["content-length"] = String(body.length);
    }
    const timeout =
      input.operation === "createSessionFromMessage" ? 90000 : 60000;
    try {
      return await this.decode(
        await this.open(url, {
          method: spec.method,
          headers,
          body,
          signal,
          totalTimeout: timeout,
          readTimeout: timeout,
          lane: requestLane(input.operation),
        }),
      );
    } catch (error) {
      throw networkError(error, signal.aborted);
    }
  }

  async decode(response: IncomingMessage): Promise<ServiceResponse> {
    const headers = Object.fromEntries(
      Object.entries(response.headers)
        .filter(([, value]) => value !== undefined)
        .map(([key, value]) => [
          key,
          Array.isArray(value) ? value.join(", ") : String(value),
        ]),
    );
    const status = response.statusCode ?? 0;
    const chunks: Buffer[] = [];
    let bytes = 0;
    for await (const chunk of response) {
      bytes += chunk.length;
      if (bytes > maximumResponseBytes) {
        response.destroy();
        throw failure(
          "response_too_large",
          "Use a file download or smaller page for this response.",
        );
      }
      // IncomingMessage already owns each Buffer. Copy once when joining the response.
      chunks.push(chunk);
    }
    const body = Buffer.concat(chunks, bytes);
    const isJson = headers["content-type"]?.includes("json");
    let data: unknown = null;
    if (body.length && isJson) {
      try {
        data = JSON.parse(body.toString("utf8"));
      } catch {
        throw failure(
          "invalid_response",
          "The background service returned an invalid response.",
        );
      }
    }
    if (status < 200 || status >= 300) {
      const value =
        data && typeof data === "object"
          ? (data as Record<string, unknown>)
          : {};
      const error = (
        value.error && typeof value.error === "object" ? value.error : value
      ) as Record<string, unknown>;
      throw failure(
        typeof error.code === "string" ? error.code : "http_error",
        typeof error.message === "string"
          ? error.message
          : "The background service rejected this request.",
        {
          status,
          retryable:
            typeof error.retryable === "boolean"
              ? error.retryable
              : status >= 500,
          request_id:
            typeof error.request_id === "string"
              ? error.request_id
              : headers["x-request-id"],
          details: { service: error.details, headers },
        },
      );
    }
    return {
      status,
      headers,
      data,
      ...(!isJson && body.length
        ? { body_base64: body.toString("base64") }
        : {}),
    };
  }
}
