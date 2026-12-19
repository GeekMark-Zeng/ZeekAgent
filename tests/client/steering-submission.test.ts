import { afterEach, expect, it, vi } from "vitest";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { SteeringSubmission } from "../../packages/client-core/conversation/steering-submission";

const bridge = { request: vi.fn() };

afterEach(() => vi.resetAllMocks());
const options = {
  path: { run_id: "run" },
  headers: { "If-Match": '"1"' },
  body: {
    kind: "steer",
    expected_generation: 2,
    input: { content_blocks: [{ type: "text", text: "Keep the API stable" }] },
  },
};
const accepted = {
  status: 202,
  headers: {},
  data: { id: "input_1", status: "pending" },
};
const conflict = () =>
  new ServiceError({
    code: "version_conflict",
    message: "Run changed",
    status: 412,
    retryable: false,
  });

it("retains the exact request after an unknown transport outcome and reuses confirmed acceptance", async () => {
  const submission = new SteeringSubmission(bridge.request, options);
  bridge.request
    .mockRejectedValueOnce(new Error("Connection lost"))
    .mockResolvedValue(accepted);
  await expect(submission.submit()).rejects.toThrow("Connection lost");
  expect(bridge.request).toHaveBeenCalledTimes(1);
  expect(await submission.submit()).toBe(accepted);
  expect(bridge.request.mock.calls[0]).toEqual(bridge.request.mock.calls[1]);
  expect(await submission.submit()).toBe(accepted);
  expect(bridge.request).toHaveBeenCalledTimes(2);
});

it.each([
  { id: "run", version: 2, generation: 3, status: "running" },
  { id: "other", version: 2, generation: 2, status: "running" },
  { id: "run", version: 2, generation: 2, status: "succeeded" },
])(
  "never redirects a rejected request into a different or finished execution: %j",
  async (fresh) => {
    const submission = new SteeringSubmission(bridge.request, options);
    bridge.request
      .mockRejectedValueOnce(conflict())
      .mockResolvedValue({ data: fresh });
    await expect(submission.submit()).rejects.toThrow("Run changed");
    expect(
      bridge.request.mock.calls.filter(([name]) => name === "submitRunInput"),
    ).toHaveLength(1);
  },
);

it("bounds version-conflict retries and creates new keys only after confirmed rejection", async () => {
  const submission = new SteeringSubmission(bridge.request, options);
  let version = 1;
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "submitRunInput") throw conflict();
    return {
      data: { id: "run", version: ++version, generation: 2, status: "running" },
    };
  });
  await expect(submission.submit()).rejects.toThrow("Run changed");
  const attempts = bridge.request.mock.calls.filter(
    ([name]) => name === "submitRunInput",
  );
  expect(attempts).toHaveLength(3);
  expect(new Set(attempts.map(([, value]) => value.requestId)).size).toBe(3);
  expect(attempts.map(([, value]) => value.body)).toEqual([
    options.body,
    options.body,
    options.body,
  ]);
});

it("shares an in-flight submission instead of sending the same input twice", async () => {
  const submission = new SteeringSubmission(bridge.request, options);
  let finish: (value: unknown) => void = () => {};
  bridge.request.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const first = submission.submit();
  const second = submission.submit();
  finish(accepted);
  expect(await first).toBe(accepted);
  expect(await second).toBe(accepted);
  expect(bridge.request).toHaveBeenCalledTimes(1);
});
