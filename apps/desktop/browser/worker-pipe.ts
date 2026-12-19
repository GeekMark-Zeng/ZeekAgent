import type { Readable, Writable } from "node:stream";

// A 24 MiB snapshot response can expand to 32 MiB in the private JSON pipe.
const maxFrame = 34 * 1024 * 1024;
type Handler = (method: string, value: unknown) => Promise<unknown> | unknown;
type Frame =
  | { event: string; value: unknown }
  | { id: number; method: string; value: unknown }
  | { id: number; ok: true; value?: unknown }
  | { id: number; ok: false; error: string; status?: number };

/** Length-prefixed requests over one execution's authenticated local pipe. */
export class BrowserWorkerPipe {
  private next = 0;
  private pending = new Map<number, { resolve(value: unknown): void; reject(error: Error): void }>();
  private length = 0;
  private failure?: Error;

  constructor(
    private input: Readable,
    private output: Writable,
    private handle: Handler,
    private event: (name: string, value: unknown) => void,
    private disconnected: (error: Error) => void,
  ) {
    input.on("readable", () => {
      try {
        while (!this.failure) {
          if (!this.length) {
            const header: Buffer | null = input.read(4);
            if (!header) return;
            this.length = header.readUInt32BE();
            if (!this.length || this.length > maxFrame) throw new Error("Invalid browser worker frame size.");
          }
          const body: Buffer | null = input.read(this.length);
          if (!body) return;
          if (body.length !== this.length) throw new Error("Incomplete browser worker frame.");
          this.length = 0;
          this.receive(JSON.parse(body.toString("utf8")) as Frame);
        }
      } catch (error) {
        this.close(error as Error);
      }
    });
    input.once("end", () => this.close());
    input.once("close", () => this.close());
    input.on("error", error => this.close(error));
    output.on("error", error => this.close(error));
  }

  private send(frame: Frame) {
    if (this.failure) throw this.failure;
    const bytes = Buffer.from(JSON.stringify(frame));
    if (bytes.length > maxFrame) throw new Error("Browser worker message exceeds its byte boundary.");
    const header = Buffer.allocUnsafe(4);
    header.writeUInt32BE(bytes.length);
    this.output.cork();
    try {
      this.output.write(header);
      this.output.write(bytes);
    } finally {
      this.output.uncork();
    }
  }

  private receive(frame: Frame) {
    if (!frame || typeof frame !== "object") throw new Error("Invalid browser worker frame.");
    if ("event" in frame) {
      this.event(frame.event, frame.value);
      return;
    }
    if (!Number.isSafeInteger(frame.id) || frame.id < 1) throw new Error("Invalid browser worker request.");
    if ("method" in frame) {
      void Promise.resolve().then(() => this.handle(frame.method, frame.value)).then(
        value => this.send({ id: frame.id, ok: true, value }),
        error => this.send({
          id: frame.id, ok: false,
          error: (error instanceof Error ? error.message : "Browser worker request failed.").slice(0, 2000),
          status: typeof error?.status === "number" ? error.status : undefined,
        }),
      ).catch(error => this.close(error));
      return;
    }
    const pending = this.pending.get(frame.id);
    if (!pending) throw new Error("Unexpected browser worker reply.");
    this.pending.delete(frame.id);
    if (frame.ok === true) pending.resolve(frame.value);
    else pending.reject(Object.assign(new Error(frame.error), { status: frame.status }));
  }

  async call<T>(method: string, value?: unknown): Promise<T> {
    const id = ++this.next;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve: result => resolve(result as T), reject });
      try {
        this.send({ id, method, value });
      } catch (error) {
        this.pending.delete(id);
        reject(error);
      }
    });
  }

  notify(event: string, value?: unknown) {
    this.send({ event, value });
  }

  close(error = new Error("The verified browser process disconnected.")) {
    if (this.failure) return;
    this.failure = error;
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
    this.input.destroy();
    this.output.destroy();
    this.disconnected(error);
  }
}
