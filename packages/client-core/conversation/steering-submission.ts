import type { Request, RequestOptions } from "../../client-sdk/transport";
import { ServiceError, type ServiceResponse } from "../../client-sdk/protocol";
import { number, record, text, versionHeaders } from "../records";

/** Retain the exact uncertain request; refresh only a proven rejected precondition. */
export class SteeringSubmission {
  private attempt: RequestOptions;
  private response?: ServiceResponse;
  private inFlight?: Promise<ServiceResponse>;

  constructor(private readonly request: Request, options: RequestOptions) {
    this.attempt = structuredClone({
      ...options,
      requestId: crypto.randomUUID(),
    });
  }

  submit(): Promise<ServiceResponse> {
    if (this.response) return Promise.resolve(this.response);
    this.inFlight ??= this.send().finally(() => {
      this.inFlight = undefined;
    });
    return this.inFlight;
  }

  private async send(): Promise<ServiceResponse> {
    for (let attempt = 0; ; attempt += 1) {
      try {
        this.response = await this.request("submitRunInput", this.attempt);
        return this.response;
      } catch (error) {
        if (
          attempt >= 2 ||
          !(error instanceof ServiceError) ||
          error.code !== "version_conflict" ||
          error.detail.status !== 412
        )
          throw error;
        const fresh = record(
          (await this.request("getRun", { path: this.attempt.path })).data,
        );
        if (
          fresh.id !== this.attempt.path?.run_id ||
          fresh.generation !== record(this.attempt.body).expected_generation ||
          !["running", "paused", "waiting_input", "waiting_approval"].includes(
            text(fresh.status),
          ) ||
          number(fresh.version) <= 0 ||
          versionHeaders(fresh)["If-Match"] ===
            this.attempt.headers?.["If-Match"]
        )
          throw error;
        this.attempt = {
          ...this.attempt,
          headers: versionHeaders(fresh),
          requestId: crypto.randomUUID(),
        };
      }
    }
  }
}
