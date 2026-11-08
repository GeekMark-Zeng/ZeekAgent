import type {
  DownloadItem,
  Session,
  WebContents,
  WebFrameMain,
  Event,
} from "electron";
import { createHash, randomUUID } from "node:crypto";
import { readFile, rm } from "node:fs/promises";
import { join } from "node:path";

const maximumBytes = 16 * 1024 * 1024;
interface DownloadResult {
  value: {
    suggested_filename: string;
    media_type: string;
    bytes: number;
    sha256: string;
  };
  files: { filename: string; kind: string; media_type: string }[];
}
interface PendingDownload {
  filename: string;
  item?: DownloadItem;
  done?: boolean;
  resolve: (result: DownloadResult) => void;
  reject: (error: Error) => void;
}

/** Only an admitted click can capture one download from the owned main frame. */
export class ControlledDownloads {
  private pending?: PendingDownload;
  private closed = false;

  constructor(
    private session: Session,
    private contents: WebContents,
    private output: string,
  ) {
    session.on("will-download", this.onDownload);
    contents.once("destroyed", this.dispose);
  }

  private onDownload = (
    event: Event,
    item: DownloadItem,
    contents: WebContents,
    frame: WebFrameMain | null,
  ) => {
    const pending = this.pending;
    const url = new URL(this.contents.getURL());
    const origin = url.protocol === "file:" ? "file://" : url.origin;
    const initiator = item.getInitiatorOrigin();
    const admitted =
      pending &&
      !pending.item &&
      !this.closed &&
      contents === this.contents &&
      frame === this.contents.mainFrame &&
      initiator === origin;
    if (!admitted || item.getTotalBytes() > maximumBytes) {
      event.preventDefault();
      if (pending)
        pending.reject(
          new Error("Download source or size exceeded its task boundary."),
        );
      return;
    }
    pending.item = item;
    // Never use an untrusted suggested filename as a host path or show a Save dialog.
    item.setSavePath(join(this.output, pending.filename));
    item.on("updated", () => {
      if (item.getReceivedBytes() > maximumBytes) item.cancel();
    });
    item.once("done", (_event, state) => {
      pending.done = true;
      void (async () => {
        if (state !== "completed")
          throw new Error("Browser download did not complete: " + state);
        const bytes = await readFile(join(this.output, pending.filename));
        if (bytes.length > maximumBytes)
          throw new Error("Download exceeds its byte boundary.");
        pending.resolve({
          value: {
            suggested_filename: item.getFilename(),
            media_type: item.getMimeType(),
            bytes: bytes.length,
            sha256: createHash("sha256").update(bytes).digest("hex"),
          },
          files: [
            {
              filename: pending.filename,
              kind: "download",
              media_type: item.getMimeType(),
            },
          ],
        });
      })().catch((error) => pending.reject(error));
    });
  };

  async capture(
    click: () => Promise<unknown>,
    index: number,
  ): Promise<DownloadResult> {
    if (this.closed || this.pending)
      throw new Error("Download ownership is unavailable.");
    let pending!: PendingDownload;
    const complete = new Promise<DownloadResult>((resolve, reject) => {
      pending = {
        filename: `download-${index}-${randomUUID()}.bin`,
        resolve,
        reject,
      };
    });
    this.pending = pending;
    const timer = setTimeout(
      () =>
        pending.reject(new Error("No completed download within 10 seconds.")),
      10000,
    );
    let retained = false;
    try {
      const [, result] = await Promise.all([click(), complete]);
      retained = true;
      return result;
    } finally {
      clearTimeout(timer);
      this.pending = undefined;
      if (!retained) {
        if (pending.item && !pending.done) pending.item.cancel();
        await rm(join(this.output, pending.filename), { force: true });
      }
    }
  }

  dispose = () => {
    if (this.closed) return;
    this.closed = true;
    this.session.removeListener("will-download", this.onDownload);
    // Retain a deny handler until the owned session is discarded.
    this.session.on("will-download", (event) => event.preventDefault());
    this.contents.removeListener("destroyed", this.dispose);
    const pending = this.pending;
    if (pending?.item && !pending.done) pending.item.cancel();
    pending?.reject(
      new Error("Download owner closed; reconcile the recorded result."),
    );
  };
}
