import type {
  ServiceRequest,
  ServiceResponse,
} from "../../../packages/client-sdk/protocol";
import { CoreClient } from "./http";
import { subscribe, type BatchSink, type EventSink } from "./sse";
import type { Subscription } from "../../../contracts/ipc/bridge";
import { download, upload } from "./files";
import { networkError } from "./errors";

export type UploadInput = Parameters<typeof upload>[1];
export type DownloadInput = Parameters<typeof download>[1];

/** Trusted-host seam. The renderer never selects a backend or gains raw network access. */
export interface ServiceTransport {
  readonly endpoint: URL;
  request(input: ServiceRequest, signal: AbortSignal): Promise<ServiceResponse>;
  subscribe(
    input: Subscription,
    signal: AbortSignal,
    sink: EventSink,
    batchSink?: BatchSink,
  ): Promise<void>;
  upload(
    input: UploadInput,
    signal: AbortSignal,
    sink: EventSink,
  ): Promise<ServiceResponse>;
  download(
    input: DownloadInput,
    signal: AbortSignal,
    sink: EventSink,
  ): Promise<number>;
  close(): void | Promise<void>;
}

export type TransportFactory = (controlClient: CoreClient) => ServiceTransport;

export const createDirectTransport: TransportFactory = (client) => ({
  endpoint: client.endpoint,
  request: (input, signal) => client.request(input, signal),
  subscribe: (input, signal, sink, batchSink) => subscribe(client, input, signal, sink, batchSink),
  upload: (input, signal, sink) =>
    upload(client, input, signal, sink).catch((error) => {
      throw networkError(error, signal.aborted);
    }),
  download: (input, signal, sink) =>
    download(client, input, signal, sink).catch((error) => {
      throw networkError(error, signal.aborted);
    }),
  close: () => client.close(),
});
