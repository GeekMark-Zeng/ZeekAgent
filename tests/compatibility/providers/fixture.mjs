// In-memory HTTP fixtures. Only loopback traffic is accepted; nothing is forwarded or persisted.
import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";

const envelope = Symbol("HTTP reply");

export function reply(status, body, headers = {}) {
  return { [envelope]: true, status, body, headers };
}

export function events(frames) {
  return reply(200, frames.join("\n\n") + "\n\n", { "Content-Type": "text/event-stream" });
}

// The handler receives ({ method, path, body }, ordinal). Return an object for
// JSON, reply() for HTTP or streaming, or null to break the connection.
export async function localModel(t, handle) {
  const calls = [];
  let failure;
  const server = createServer(async (request, response) => {
    try {
      assert.equal(request.socket.remoteAddress, "127.0.0.1");
      assert.ok(["POST", "GET"].includes(request.method));
      const chunks = [];
      let bytes = 0;
      for await (const chunk of request) {
        assert.ok((bytes += chunk.length) <= 8 * 1024 * 1024, "Oversized loopback input");
        chunks.push(chunk);
      }
      const body = bytes === 0 ? null : JSON.parse(Buffer.concat(chunks).toString("utf8"));
      const call = { method: request.method, path: request.url, body };
      const ordinal = calls.push(call);
      const output = await handle(call, ordinal);
      if (output === null) {
        response.destroy();
        return;
      }
      assert.notEqual(output, undefined, "Missing stub reply");
      const result = output[envelope] ? output : reply(200, output);
      const content =
        typeof result.body === "string" || Buffer.isBuffer(result.body) ? result.body : JSON.stringify(result.body);
      response.writeHead(result.status, { "Content-Type": "application/json", ...result.headers });
      response.end(content);
    } catch (error) {
      failure ??= error;
      response.destroy();
    }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const check = () => {
    if (failure) throw failure;
  };
  const close = async () => {
    if (server.listening) {
      const closed = once(server, "close");
      server.close();
      server.closeAllConnections();
      await closed;
    }
    check();
  };
  t.after(close);
  return { endpoint: "http://127.0.0.1:" + server.address().port + "/v1", calls, check, close };
}

const usage = {
  input_tokens: 1032,
  output_tokens: 25,
  total_tokens: 1057,
  input_tokens_details: { cached_tokens: 1024 },
  output_tokens_details: { reasoning_tokens: 2 },
};

export function responses(index, options) {
  const { text, tool, args, incomplete = false } = options;
  const id = "resp_" + index;
  const itemId = "item_" + index;
  const status = incomplete ? "incomplete" : "completed";
  const frames = [
    {
      type: "response.created",
      response: { id, status: "in_progress", output: [] },
    },
  ];
  const identity = { output_index: 0, item_id: itemId };
  const item = tool
    ? { type: "function_call", name: tool, call_id: "call_" + index, arguments: "" }
    : { type: "message", role: "assistant", content: [] };
  item.id = itemId;
  item.status = "in_progress";
  frames.push({ type: "response.output_item.added", output_index: 0, item: { ...item } });
  if (tool) {
    const encoded = JSON.stringify(args);
    for (const delta of [encoded.slice(0, 5), encoded.slice(5)].filter(Boolean)) {
      frames.push({ type: "response.function_call_arguments.delta", ...identity, delta });
    }
    item.arguments = encoded;
    frames.push({ type: "response.function_call_arguments.done", ...identity, arguments: encoded, name: tool });
  } else {
    assert.equal(typeof text, "string");
    frames.push({ type: "response.output_text.delta", ...identity, content_index: 0, delta: text });
    item.content = [{ type: "output_text", text, annotations: [] }];
  }
  item.status = "completed";
  frames.push({ type: "response.output_item.done", output_index: 0, item });
  frames.push({
    type: "response." + status,
    response: {
      id,
      status,
      output: [item],
      error: null,
      usage: options.usage ?? usage,
      incomplete_details: incomplete ? { reason: "max_output_tokens" } : null,
    },
  });
  return events(
    frames.map(
      (frame, sequence_number) => "event: " + frame.type + "\ndata: " + JSON.stringify({ ...frame, sequence_number }),
    ),
  );
}
